"use strict";

const taskCsrf = document.querySelector('meta[name="csrf-token"]').content;
const taskById = (id) => document.getElementById(id);

function taskMessage(id, text, isError = false) {
  const element = taskById(id);
  element.textContent = text;
  if (element.tagName === "P" && element.classList.contains("notice")) {
    element.className = `notice ${isError ? "error" : "success"}`;
    element.hidden = false;
  } else {
    element.classList.toggle("error-message", isError);
  }
}

function makeTaskRequestData(values = {}) {
  const data = new FormData();
  data.set("csrf_token", taskCsrf);
  for (const [key, value] of Object.entries(values)) data.set(key, value);
  return data;
}

async function getTaskData() {
  const response = await fetch("/api/tasks", { credentials: "same-origin", cache: "no-store" });
  if (response.status === 401) {
    window.location.assign("/login");
    throw new Error("Sesión caducada.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function renderTasks(tasks) {
  const list = taskById("task-list");
  list.replaceChildren();
  if (!tasks.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No se encontraron tareas cron.";
    list.append(empty);
    return;
  }
  for (const task of tasks) {
    const item = document.createElement("article");
    item.className = "task-item managed-task";
    const title = document.createElement("strong");
    title.textContent = task.name;
    const freq = document.createElement("span");
    freq.textContent = task.frequency;
    const state = document.createElement("span");
    state.className = "muted";
    state.textContent = `${task.state === "scheduled" ? "Programada" : "Cron inactivo"}${task.managed ? " · Administrada por Control Center" : " · Existente, solo lectura"}`;
    item.append(title, freq, state);
    if (task.next_run) {
      const next = document.createElement("span");
      next.className = "muted";
      next.textContent = `Próxima ejecución: ${new Date(task.next_run).toLocaleString()}`;
      item.append(next);
    }
    if (task.managed && task.task_id) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "row-button danger-button";
      remove.textContent = "Eliminar tarea administrada";
      remove.addEventListener("click", async () => {
        if (!window.confirm("¿Eliminar esta tarea creada por Control Center? Las otras entradas del crontab se conservarán.")) return;
        try {
          const response = await fetch(`/api/tasks/${encodeURIComponent(task.task_id)}/delete`, {
            method: "POST",
            body: makeTaskRequestData(),
            credentials: "same-origin",
          });
          const result = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
          taskMessage("task-message", "Tarea eliminada; el crontab anterior quedó respaldado.");
          await loadTasks();
        } catch (error) {
          taskMessage("task-message", error.message, true);
        }
      });
      item.append(remove);
    }
    list.append(item);
  }
}

async function loadTasks() {
  try {
    const data = await getTaskData();
    const state = data.crond_state;
    taskById("crond-state").textContent = state === "active" ? "Cron activo" : state === "inactive" ? "Cron inactivo" : "Cron no disponible";
    taskById("start-cron").disabled = state === "active";
    taskById("stop-cron").disabled = state !== "active";
    taskById("crontab-message").classList.remove("error-message");
    taskById("service-message").classList.remove("error-message");
    taskById("crontab-message").textContent = `${data.tasks.length} tarea(s). Solo se editan las tareas creadas por el panel.`;
    renderTasks(data.tasks || []);
  } catch (error) {
    taskMessage("crontab-message", error.message, true);
  }
}

taskById("frequency").addEventListener("change", (event) => {
  taskById("weekday").disabled = event.target.value !== "weekly";
});
taskById("weekday").disabled = true;

taskById("task-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const [hour, minute] = taskById("task-time").value.split(":");
  const frequencyLabel = taskById("frequency").value === "daily"
    ? `cada día a las ${hour}:${minute}`
    : `cada semana el día ${taskById("weekday").selectedOptions[0].textContent} a las ${hour}:${minute}`;
  if (!window.confirm(`¿Agregar el respaldo ${frequencyLabel} al crontab? Se guardará una copia antes del cambio.`)) return;
  try {
    const response = await fetch("/api/tasks", {
      method: "POST",
      body: makeTaskRequestData({
        frequency: taskById("frequency").value,
        weekday: taskById("weekday").value,
        hour,
        minute,
      }),
      credentials: "same-origin",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    taskMessage("task-message", `Tarea agregada: ${result.frequency}. Se guardó una copia del crontab anterior.`);
    await loadTasks();
  } catch (error) {
    taskMessage("task-message", error.message, true);
  }
});

async function controlCron(action) {
  const prompt = action === "stop"
    ? "¿Detener cron? Las tareas programadas dejarán de ejecutarse hasta volver a iniciarlo."
    : "¿Iniciar cron? Se activarán las tareas que ya están en el crontab.";
  if (!window.confirm(prompt)) return;
  taskById("start-cron").disabled = true;
  taskById("stop-cron").disabled = true;
  try {
    const response = await fetch(`/api/services/crond/${action}`, {
      method: "POST",
      body: makeTaskRequestData(),
      credentials: "same-origin",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    taskMessage("service-message", action === "start" ? "Cron está activo." : "Cron está detenido.");
    await loadTasks();
  } catch (error) {
    taskMessage("service-message", error.message, true);
    await loadTasks();
  }
}

taskById("start-cron").addEventListener("click", () => controlCron("start"));
taskById("stop-cron").addEventListener("click", () => controlCron("stop"));

loadTasks();
window.setInterval(loadTasks, 30000);
