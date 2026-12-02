"use strict";

const fileUi = {
  root: "server",
  path: "",
  csrf: document.querySelector('meta[name="csrf-token"]').content,
};

const fileById = (id) => document.getElementById(id);

function fileFormatBytes(value) {
  if (!Number.isFinite(Number(value))) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = Number(value);
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  return `${amount.toFixed(index ? 1 : 0)} ${units[index]}`;
}

function fileFormatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function showFileMessage(message, isError = false) {
  const alert = fileById("file-alert");
  alert.textContent = message;
  alert.className = `notice ${isError ? "error" : "success"}`;
  alert.hidden = false;
}

function clearFileMessage() {
  const alert = fileById("file-alert");
  alert.textContent = "";
  alert.hidden = true;
}

function formData(fields) {
  const data = new FormData();
  data.set("csrf_token", fileUi.csrf);
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

async function postFileAction(url, fields, file = null) {
  const data = formData(fields);
  if (file) data.set("file", file);
  const response = await fetch(url, {
    method: "POST",
    body: data,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401) {
    window.location.assign("/login");
    return null;
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `La operación falló (${response.status}).`);
  return payload;
}

function renderPath() {
  const rootName = fileById("root-select").selectedOptions[0]?.textContent || "Carpeta";
  fileById("current-location").textContent = rootName;
  fileById("current-path").textContent = fileUi.path ? `/${fileUi.path}` : "/";
  fileById("go-up").disabled = !fileUi.path;
}

function appendCell(row, content, className = "") {
  const cell = document.createElement("td");
  if (className) cell.className = className;
  cell.textContent = content;
  row.append(cell);
  return cell;
}

function addButton(container, label, handler, className = "row-button") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", handler);
  container.append(button);
}

function renderEntries(data) {
  const body = fileById("file-rows");
  body.replaceChildren();
  if (!data.entries.length) {
    const row = document.createElement("tr");
    appendCell(row, "Esta carpeta está vacía.", "muted").colSpan = 5;
    body.append(row);
  }
  for (const entry of data.entries) {
    const row = document.createElement("tr");
    const nameCell = document.createElement("td");
    const name = document.createElement(entry.kind === "directory" ? "button" : "span");
    name.textContent = entry.name;
    name.className = entry.kind === "directory" ? "folder-link" : "file-name";
    if (entry.kind === "directory") {
      name.type = "button";
      name.addEventListener("click", () => {
        fileUi.path = entry.path;
        loadFiles();
      });
    }
    nameCell.append(name);
    row.append(nameCell);
    appendCell(row, entry.kind === "directory" ? "Carpeta" : entry.kind === "file" ? "Archivo" : entry.kind === "symlink" ? "Enlace bloqueado" : "Tipo no permitido");
    appendCell(row, entry.kind === "file" ? fileFormatBytes(entry.size_bytes) : "—");
    appendCell(row, fileFormatDate(entry.modified_at));
    const actions = document.createElement("td");
    actions.className = "row-actions";
    if (entry.kind === "file" && !entry.blocked) {
      const download = document.createElement("a");
      download.className = "row-button link-button";
      download.textContent = "Descargar";
      const query = new URLSearchParams({ root: fileUi.root, path: entry.path });
      download.href = `/api/files/download?${query.toString()}`;
      actions.append(download);
    }
    if ((entry.kind === "file" || entry.kind === "directory") && !entry.blocked) {
      addButton(actions, "Renombrar", async () => {
        const newName = window.prompt("Escribe el nuevo nombre:", entry.name);
        if (newName === null || !newName.trim()) return;
        try {
          await postFileAction("/api/files/rename", { root: fileUi.root, path: entry.path, new_name: newName });
          showFileMessage("Elemento renombrado.");
          await loadFiles();
        } catch (error) {
          showFileMessage(error.message, true);
        }
      });
      addButton(actions, "Eliminar", async () => {
        const message = entry.kind === "directory"
          ? `¿Eliminar la carpeta vacía “${entry.name}”? Las carpetas con contenido no se eliminan.`
          : `¿Eliminar “${entry.name}”? Esta acción no se puede deshacer.`;
        if (!window.confirm(message)) return;
        try {
          await postFileAction("/api/files/delete", { root: fileUi.root, path: entry.path });
          showFileMessage("Elemento eliminado.");
          await loadFiles();
        } catch (error) {
          showFileMessage(error.message, true);
        }
      }, "row-button danger-button");
    }
    row.append(actions);
    body.append(row);
  }
  if (data.truncated) showFileMessage("Se muestran los primeros 500 elementos.");
}

async function loadFiles() {
  clearFileMessage();
  renderPath();
  const query = new URLSearchParams({ root: fileUi.root, path: fileUi.path });
  try {
    const response = await fetch(`/api/files?${query.toString()}`, {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `No se pudo consultar la carpeta (${response.status}).`);
    fileUi.root = data.root;
    renderPath();
    renderEntries(data);
    if (data.truncated) showFileMessage("Se muestran los primeros 500 elementos.");
  } catch (error) {
    showFileMessage(error.message, true);
  }
}

fileById("root-select").addEventListener("change", (event) => {
  fileUi.root = event.target.value;
  fileUi.path = "";
  loadFiles();
});

fileById("go-up").addEventListener("click", () => {
  fileUi.path = fileUi.path.split("/").slice(0, -1).join("/");
  loadFiles();
});

fileById("new-folder").addEventListener("click", async () => {
  const name = window.prompt("Nombre de la carpeta nueva:");
  if (name === null || !name.trim()) return;
  try {
    await postFileAction("/api/files/folder", { root: fileUi.root, path: fileUi.path, name });
    showFileMessage("Carpeta creada.");
    await loadFiles();
  } catch (error) {
    showFileMessage(error.message, true);
  }
});

fileById("upload-input").addEventListener("change", async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    await postFileAction("/api/files/upload", { root: fileUi.root, path: fileUi.path }, file);
    showFileMessage("Archivo subido.");
    await loadFiles();
  } catch (error) {
    showFileMessage(error.message, true);
  } finally {
    event.target.value = "";
  }
});

loadFiles();
