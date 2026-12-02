"use strict";

const byId = (id) => document.getElementById(id);

function formatDuration(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "No disponible";
  let seconds = Math.max(0, Math.floor(Number(value)));
  const days = Math.floor(seconds / 86400);
  seconds %= 86400;
  const hours = Math.floor(seconds / 3600);
  seconds %= 3600;
  const minutes = Math.floor(seconds / 60);
  if (days) return `${days} d ${hours} h`;
  if (hours) return `${hours} h ${minutes} min`;
  return `${minutes} min`;
}

function formatBytes(value) {
  if (!Number.isFinite(Number(value))) return "No disponible";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = Number(value);
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${amount.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

function formatDate(value) {
  if (!value) return "No disponible";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "No disponible" : date.toLocaleString();
}

function statusLabel(value) {
  return ({
    active: "Activo",
    inactive: "Inactivo",
    unknown: "No disponible",
    scheduled: "Programada",
    paused: "Sin ejecutor activo",
    success: "Completado",
    error: "Error registrado",
    incomplete: "Sin cierre registrado",
    interrupted: "Interrumpido",
    running: "En curso",
    timeout: "Tiempo excedido",
    not_scheduled: "Sin programar",
    on_time: "Al día",
    grace: "Dentro del margen",
    in_progress: "En curso",
    overdue: "Atrasado",
    ok: "Disponible",
    sin_index: "Falta index.html",
    sin_respuesta_http: "Sin respuesta HTTP",
    unavailable: "Registro no disponible",
    empty: "Sin tareas",
  })[value] || value || "No disponible";
}

function createCard(title, detail, state, meterValue = null) {
  const card = document.createElement("article");
  card.className = "metric-card compact-card";
  const eyebrow = document.createElement("p");
  eyebrow.className = "eyebrow";
  eyebrow.textContent = title;
  const heading = document.createElement("h2");
  heading.textContent = statusLabel(state);
  const paragraph = document.createElement("p");
  paragraph.className = "muted";
  paragraph.textContent = detail;
  const badge = document.createElement("span");
  badge.className = `state-badge state-${state || "unknown"}`;
  badge.textContent = statusLabel(state);
  card.append(eyebrow, heading, paragraph, badge);
  if (meterValue !== null && Number.isFinite(meterValue)) {
    const meter = document.createElement("progress");
    meter.className = "meter-progress";
    meter.max = 100;
    meter.value = Math.max(0, Math.min(100, meterValue));
    card.append(meter);
  }
  return card;
}


function renderStatus(data) {
  const panelWarning = byId("panel-warning");
  const warnings = [];
  if (data.panel_warning) {
    warnings.push(data.panel_warning);
  } else if (data.https_panel && data.https_panel.state && data.https_panel.state !== "active") {
    warnings.push("El panel HTTPS (nginx) no responde como se esperaba. Revisa control-center-https en Termux.");
  }
  if (data.health_warning) {
    warnings.push(data.health_warning);
  }
  if (warnings.length) {
    panelWarning.hidden = false;
    panelWarning.textContent = warnings.join(" ");
  } else {
    panelWarning.hidden = true;
    panelWarning.textContent = "";
  }
  byId("status-message").textContent = "Estado actualizado.";
  byId("status-message").className = "notice success";
  byId("updated-at").textContent = formatDate(data.updated_at);
  byId("device-uptime").textContent = formatDuration(data.device_uptime_seconds);
  byId("app-uptime").textContent = formatDuration(data.application_uptime_seconds);

  const memory = data.memory;
  if (memory && Number(memory.total_bytes) > 0) {
    const percent = (Number(memory.used_bytes) / Number(memory.total_bytes)) * 100;
    byId("memory-value").textContent = `${percent.toFixed(0)}% usado`;
    byId("memory-detail").textContent = `${formatBytes(memory.used_bytes)} de ${formatBytes(memory.total_bytes)} · ${formatBytes(memory.available_bytes)} disponibles`;
    byId("memory-meter").value = Math.max(0, Math.min(100, percent));
  } else {
    byId("memory-value").textContent = "No disponible";
    byId("memory-detail").textContent = "Termux no pudo consultar /proc/meminfo";
    byId("memory-meter").value = 0;
  }

  const temperature = data.temperature;
  if (temperature && typeof temperature.celsius === "number") {
    byId("temperature-value").textContent = `${temperature.celsius.toFixed(1)} °C`;
    byId("temperature-detail").textContent = `${temperature.sensors} sensor(es) válido(s) · máxima del dispositivo`;
  } else {
    byId("temperature-value").textContent = "No disponible";
    byId("temperature-detail").textContent = "Sin sensores térmicos legibles en este dispositivo";
  }

  const load = data.load_average;
  if (Array.isArray(load) && load.length === 3) {
    byId("load-value").textContent = load.map((value) => Number(value).toFixed(2)).join(" · ");
    byId("load-detail").textContent = "Carga media 1 / 5 / 15 min";
  } else {
    byId("load-value").textContent = "No disponible";
    byId("load-detail").textContent = "Termux no pudo consultar /proc/loadavg";
  }

  const storage = byId("storage-cards");
  storage.replaceChildren();
  for (const volume of data.storage || []) {
    const usedPercent = volume.available && volume.total_bytes
      ? (Number(volume.used_bytes) / Number(volume.total_bytes)) * 100
      : null;
    const detail = volume.available
      ? `${formatBytes(volume.free_bytes)} libres de ${formatBytes(volume.total_bytes)}`
      : "Ruta no disponible";
    storage.append(createCard(volume.label, detail, volume.available ? "active" : "unknown", usedPercent));
  }

  const services = byId("service-cards");
  services.replaceChildren();
  for (const service of data.services || []) {
    services.append(createCard(service.label, "Consulta de proceso", service.state));
  }

  byId("backup-state").textContent = statusLabel(data.backup?.state);
  const lastRun = data.backup?.last_started ? `Último inicio: ${formatDate(data.backup.last_started)}` : "No hay inicio registrado";
  const lastComplete = data.backup?.last_completed ? `Último éxito: ${formatDate(data.backup.last_completed)}` : "No hay finalización correcta registrada";
  const lastError = data.backup?.last_error ? ` · Error registrado: ${formatDate(data.backup.last_error)}` : "";
  const schedule = data.backup?.schedule || {};
  const scheduleState = `Programación: ${statusLabel(schedule.state)}`;
  const nextRun = schedule.next_run ? ` · Próxima ejecución: ${formatDate(schedule.next_run)}` : "";
  byId("backup-detail").textContent = `${lastRun} · ${lastComplete}${lastError} · ${scheduleState}${nextRun}`;

  const cron = data.cron || {};
  byId("cron-source").textContent = cron.source === "available" ? `Daemon: ${statusLabel((data.services || []).find((item) => item.id === "crond")?.state)}` : statusLabel(cron.source);
  const tasks = byId("cron-tasks");
  tasks.replaceChildren();
  if (!cron.tasks?.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No se detectaron tareas en el crontab.";
    tasks.append(empty);
  } else {
    for (const task of cron.tasks) {
      const item = document.createElement("div");
      item.className = "task-item";
      const name = document.createElement("strong");
      name.textContent = task.name;
      const frequency = document.createElement("span");
      frequency.textContent = task.frequency;
      const state = document.createElement("span");
      state.className = "muted";
      state.textContent = statusLabel(task.state);
      item.append(name, frequency, state);
      if (task.next_run) {
        const next = document.createElement("span");
        next.className = "muted";
        next.textContent = `Próxima: ${formatDate(task.next_run)}`;
        item.append(next);
      }
      tasks.append(item);
    }
  }
}

async function loadStatus() {
  try {
    const response = await fetch("/api/status", { credentials: "same-origin", cache: "no-store" });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    renderStatus(await response.json());
  } catch (_error) {
    byId("status-message").textContent = "No fue posible consultar el estado. Se volverá a intentar automáticamente.";
    byId("status-message").className = "notice error";
  }
}

function historyItem(title, startedAt, finishedAt, state, details = "") {
  const item = document.createElement("div");
  item.className = "task-item";
  const name = document.createElement("strong");
  name.textContent = `${title} · ${statusLabel(state)}`;
  const started = document.createElement("span");
  started.textContent = `Inicio: ${formatDate(startedAt)}`;
  item.append(name, started);
  if (finishedAt) {
    const finished = document.createElement("span");
    finished.textContent = `Fin: ${formatDate(finishedAt)}`;
    item.append(finished);
  }
  if (details) {
    const output = document.createElement("pre");
    output.className = "backup-output";
    output.textContent = details;
    item.append(output);
  }
  return item;
}

async function loadBackupHistory() {
  const button = byId("run-backup");
  try {
    const response = await fetch("/api/backup/history", { credentials: "same-origin", cache: "no-store" });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const running = (data.manual_runs || []).some((run) => run.status === "running");
    button.disabled = !data.script_available || running;
    if (!data.script_available) {
      byId("backup-action-message").textContent = "El script no está disponible o no tiene permiso de ejecución.";
    } else if (running) {
      byId("backup-action-message").textContent = "Ya hay un respaldo iniciado desde el panel.";
    }
    const logHistory = byId("backup-log-history");
    logHistory.replaceChildren();
    const manualHistory = byId("backup-manual-history");
    manualHistory.replaceChildren();
    for (const run of data.log_history || []) {
      const errors = Array.isArray(run.errors) ? run.errors.join("\n") : "";
      logHistory.append(historyItem(run.step || "Respaldo", run.started_at, run.finished_at, run.status, errors));
    }
    if (!logHistory.childElementCount) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "El registro no contiene ejecuciones completas.";
      logHistory.append(empty);
    }
    for (const run of data.manual_runs || []) {
      const detail = [run.actor ? `Usuario: ${run.actor}` : "", run.error, run.output_tail]
        .filter(Boolean)
        .join("\n");
      manualHistory.append(historyItem(`Ejecución #${run.id}`, run.started_at, run.finished_at, run.status, detail));
    }
    if (!manualHistory.childElementCount) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "Todavía no hay ejecuciones manuales desde el panel.";
      manualHistory.append(empty);
    }
  } catch (_error) {
    byId("backup-action-message").textContent = "No fue posible consultar el historial del respaldo.";
  }
}

async function pollBackupRun(runId) {
  try {
    const response = await fetch(`/api/backup/runs/${encodeURIComponent(runId)}`, {
      credentials: "same-origin",
      cache: "no-store",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    byId("backup-state").textContent = statusLabel(data.status);
    byId("backup-action-message").textContent = data.status === "running"
      ? "El respaldo está ejecutándose. Puede tardar varios minutos."
      : `Ejecución ${statusLabel(data.status).toLowerCase()}.`;
    byId("run-backup").disabled = data.status === "running";
    if (data.error || data.output_tail) {
      byId("backup-detail").textContent = [data.error, data.output_tail].filter(Boolean).join("\n");
    }
    if (data.status === "running") {
      window.setTimeout(() => pollBackupRun(runId), 2000);
    } else {
      await loadBackupHistory();
      await loadStatus();
    }
  } catch (error) {
    byId("backup-action-message").textContent = `No se pudo consultar el resultado: ${error.message}`;
    byId("run-backup").disabled = false;
  }
}

byId("run-backup").addEventListener("click", async () => {
  if (!window.confirm("¿Ejecutar respaldo ahora? Se usará el script existente, sin modificarlo. La operación puede tardar varios minutos.")) return;
  const button = byId("run-backup");
  button.disabled = true;
  byId("backup-action-message").textContent = "Iniciando respaldo…";
  const data = new FormData();
  data.set("csrf_token", document.querySelector('meta[name="csrf-token"]').content);
  try {
    const response = await fetch("/api/backup/run", {
      method: "POST",
      body: data,
      credentials: "same-origin",
      cache: "no-store",
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    await pollBackupRun(result.run_id);
  } catch (error) {
    byId("backup-action-message").textContent = error.message;
    button.disabled = false;
  }
});

loadStatus();
loadBackupHistory();
window.setInterval(() => {
  loadStatus();
  loadBackupHistory();
}, 30000);
