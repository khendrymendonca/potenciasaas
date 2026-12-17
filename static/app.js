let currentPage = 1;
let motoboysList = [];
let formasList = [];
let pendingBaixaIds = [];
let currentRides = [];

const fmtBRL = (v) =>
  Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

const fmtDateBR = (iso) => {
  if (!iso || iso.length < 10) return "-";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${y}`;
};

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "#ef4444" : "#3b82f6";
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3500);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Erro na requisição");
  return data;
}

// --- Navigation ---
function goToTab(tab, subTab = null) {
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });

  if (tab === "dashboard") loadDashboard();
  if (tab === "motoboys") loadMotoboys();

  if (tab === "caixa") {
    const target = subTab || "corridas";
    switchSubTab("caixa", target);
  }
  if (tab === "clientes") {
    const target = subTab || "devedores";
    switchSubTab("clientes", target);
  }
  if (tab === "config") {
    const target = subTab || "formas";
    switchSubTab("config", target);
  }
}

function switchSubTab(group, sub) {
  const ctrl = document.querySelector(`.segmented-control[data-group="${group}"]`);
  if (ctrl) {
    ctrl.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.sub === sub);
    });
  }
  document.querySelectorAll(`#tab-${group} .sub-panel`).forEach((p) => {
    p.classList.toggle("active", p.id === `sub-${group}-${sub}`);
  });

  if (group === "caixa" && sub === "corridas") loadRides(currentPage);
  if (group === "caixa" && sub === "acerto") {
    if (!document.getElementById("ac-data-inicio").value && !document.getElementById("ac-data-fim").value) {
      setAcertoPreset("hoje");
    } else {
      loadAcerto();
    }
  }
  if (group === "clientes" && sub === "devedores") loadDebtors();
  if (group === "clientes" && sub === "relatorio") loadRelatorioCliente();
  if (group === "config" && sub === "formas") loadFormas();
  if (group === "config" && sub === "nomenclatura") loadNomenclatura();
  if (group === "config" && sub === "sheets") loadStatus();
}

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => goToTab(btn.dataset.tab));
});

function closeModal(id) {
  document.getElementById(id).classList.remove("open");
}

function openModal(id) {
  document.getElementById(id).classList.add("open");
}

// --- Status & Settings ---
async function loadStatus() {
  const st = await api("/api/status");
  const dot = document.getElementById("status-dot");
  const lbl = document.getElementById("status-mode-label");
  const sub = document.getElementById("status-mode-sub");

  if (st.storage_mode === "sheets") {
    dot.className = "status-dot sheets";
    lbl.textContent = "Google Sheets Ativo";
    sub.textContent = st.spreadsheet_id ? `ID: ${st.spreadsheet_id.slice(0, 12)}...` : "Conectado";
  } else {
    dot.className = "status-dot local";
    lbl.textContent = "Modo Local (Demo)";
    sub.textContent = "SQLite local ativo";
  }

  document.getElementById("cfg-mode").value = st.configured_mode || "local";
  document.getElementById("cfg-sheet-id").value = st.spreadsheet_id || "";
  document.getElementById("cfg-excel-path").value = st.excel_source_path || "";
  document.getElementById("cfg-cred-status").textContent = st.credentials_exists
    ? "credentials.json encontrado no servidor."
    : "credentials.json ainda não enviado.";
  if (st.app_version) {
    const vLbl = document.getElementById("app-version-label");
    if (vLbl) vLbl.textContent = `v${st.app_version}`;
  }
}

async function saveSettings() {
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        storage_mode: document.getElementById("cfg-mode").value,
        spreadsheet_id: document.getElementById("cfg-sheet-id").value,
        excel_source_path: document.getElementById("cfg-excel-path").value,
        credentials_json: document.getElementById("cfg-credentials").value,
      }),
    });
    showToast("Configurações salvas!");
    await loadStatus();
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function initSheets() {
  try {
    await saveSettings();
    const res = await api("/api/sheets/init", { method: "POST" });
    showToast(`Conectado à planilha "${res.info.title}"!`);
    await loadStatus();
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function syncNow() {
  try {
    await api("/api/sheets/sync", { method: "POST" });
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
    showToast("Dados sincronizados!");
  } catch (e) {
    showToast(e.message, true);
  }
}

async function importExcelBase() {
  const box = document.getElementById("import-result");
  box.textContent = "Importando registros da aba Base... aguarde.";
  try {
    const res = await api("/api/import-base", {
      method: "POST",
      body: JSON.stringify({
        excel_path: document.getElementById("cfg-excel-path").value,
        replace_existing: document.getElementById("cfg-replace").checked,
      }),
    });
    box.textContent = `Importação concluída: ${res.imported} corridas importadas (${res.pending_count} pendentes), ${res.motoboys_count} motoboys e ${res.methods_count} formas de pagamento. (${res.skipped} linhas vazias ignoradas)`;
    showToast("Aba Base importada com sucesso!");
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (e) {
    box.textContent = `Erro: ${e.message}`;
    showToast(e.message, true);
  }
}

// --- Reference Data (Motoboys & Formas) ---
async function loadRefs() {
  const [mbRes, fpRes] = await Promise.all([api("/api/motoboys"), api("/api/formas-pagamento")]);
  motoboysList = mbRes.items;
  formasList = fpRes.items;

  const fMb = document.getElementById("f-motoboy");
  const rMb = document.getElementById("ride-motoboy");
  const acMb = document.getElementById("ac-motoboy");
  fMb.innerHTML = '<option value="">Todos</option>';
  rMb.innerHTML = '<option value="">Selecione...</option>';
  acMb.innerHTML = '<option value="">Todos</option>';
  motoboysList.forEach((m) => {
    fMb.innerHTML += `<option value="${m.nome}">${m.nome}</option>`;
    acMb.innerHTML += `<option value="${m.nome}">${m.nome}</option>`;
    if (m.ativo !== "Não") {
      rMb.innerHTML += `<option value="${m.nome}">${m.nome}</option>`;
    }
  });

  const fFp = document.getElementById("f-forma");
  const rFp = document.getElementById("ride-forma");
  const rFb = document.getElementById("ride-forma-baixa");
  const bFp = document.getElementById("baixa-forma");
  fFp.innerHTML = '<option value="">Todas</option>';
  rFp.innerHTML = "";
  rFb.innerHTML = '<option value="">(Nenhuma)</option>';
  bFp.innerHTML = "";
  formasList.forEach((f) => {
    fFp.innerHTML += `<option value="${f.nome}">${f.nome}</option>`;
    if (f.ativo !== "Não") {
      rFp.innerHTML += `<option value="${f.nome}">${f.nome}</option>`;
      if (f.gera_pendencia !== "Sim") {
        rFb.innerHTML += `<option value="${f.nome}">${f.nome}</option>`;
        bFp.innerHTML += `<option value="${f.nome}">${f.nome}</option>`;
      }
    }
  });

  try {
    const cliRes = await api("/api/nomenclatura?campo=cliente");
    const dl = document.getElementById("f-clientes-list");
    if (dl) {
      dl.innerHTML = cliRes.items.map((i) => `<option value="${i.valor}"></option>`).join("");
    }
  } catch {
    // ignore
  }
}

// --- Corridas ---
async function loadRides(page = 1) {
  currentPage = page;
  const params = new URLSearchParams({
    page,
    per_page: 50,
    data_inicio: document.getElementById("f-data-inicio").value,
    data_fim: document.getElementById("f-data-fim").value,
    status: document.getElementById("f-status").value,
    motoboy: document.getElementById("f-motoboy").value,
    cliente: document.getElementById("f-cliente").value,
    forma_pagamento: document.getElementById("f-forma").value,
    busca: document.getElementById("f-busca").value,
  });

  const data = await api(`/api/corridas?${params.toString()}`);
  currentRides = data.items;

  document.getElementById("kpi-count").textContent = data.summary.total_corridas;
  document.getElementById("kpi-total").textContent = fmtBRL(data.summary.total_valor);
  document.getElementById("kpi-motoboy").textContent = fmtBRL(data.summary.total_motoboy);
  document.getElementById("kpi-empresa").textContent = fmtBRL(data.summary.total_empresa);
  document.getElementById("kpi-pendente").textContent = fmtBRL(data.summary.total_pendente);
  document.getElementById("kpi-pendente-qtd").textContent = `${data.summary.qtd_pendente} corridas`;

  const tbody = document.getElementById("rides-tbody");
  const chkAll = document.getElementById("rides-check-all");
  if (chkAll) chkAll.checked = false;
  if (!data.items.length) {
    tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;color:#94a3b8;padding:24px;">Nenhuma corrida encontrada.</td></tr>';
  } else {
    tbody.innerHTML = data.items
      .map((r) => {
        const isPend = r.status === "Pendente";
        const needsBaixa = isPend || !r.forma_baixa;
        return `
        <tr class="${isPend ? "row-pending" : ""}">
          <td><input type="checkbox" class="ride-chk" value="${r.id}" onchange="updateBulkBar()" /></td>
          <td class="nowrap">${fmtDateBR(r.data)}</td>
          <td>
            <div>${r.cliente || '<span class="text-muted">-</span>'}</div>
            ${r.destinatario ? `<div class="sub-line text-accent">Dest: ${r.destinatario}</div>` : ""}
          </td>
          <td><strong>${r.origem}</strong> → ${r.destino}</td>
          <td>${r.motoboy || "-"}</td>
          <td class="nowrap">
            <strong>${fmtBRL(r.valor)}</strong>
            <div class="sub-line text-muted">Rep: ${fmtBRL(r.valor_motoboy)}</div>
          </td>
          <td>
            <div>${r.forma_pagamento}</div>
            ${r.forma_baixa ? `<div class="sub-line text-success">Baixa: ${r.forma_baixa}</div>` : ""}
          </td>
          <td>
            <span class="status-badge ${isPend ? "status-pendente" : "status-pago"}">
              ${r.status}
            </span>
          </td>
          <td class="actions-cell">
            ${needsBaixa ? `<button class="btn btn-success btn-xs" onclick="openBaixaModal(['${r.id}'], '${r.cliente || r.origem}')">${isPend ? "Dar Baixa" : "Baixar"}</button>` : ""}
            <button class="btn btn-secondary btn-xs" onclick="editRide('${r.id}')">Editar</button>
            <button class="btn btn-danger btn-xs" onclick="deleteRide('${r.id}')">Excluir</button>
          </td>
        </tr>`;
      })
      .join("");
  }

  const pag = document.getElementById("rides-pagination");
  pag.innerHTML = `
    <span>Página ${data.page} de ${data.total_pages} (${data.total} registros)</span>
    <div class="btn-row">
      <button class="btn btn-secondary btn-xs" ${data.page <= 1 ? "disabled" : ""} onclick="loadRides(${data.page - 1})">Anterior</button>
      <button class="btn btn-secondary btn-xs" ${data.page >= data.total_pages ? "disabled" : ""} onclick="loadRides(${data.page + 1})">Próxima</button>
    </div>
  `;
  updateBulkBar();
}

function getSelectedRideIds() {
  return Array.from(document.querySelectorAll(".ride-chk:checked")).map((c) => c.value);
}

function toggleAllRides(checked) {
  document.querySelectorAll(".ride-chk").forEach((c) => {
    c.checked = checked;
  });
  updateBulkBar();
}

function updateBulkBar() {
  const ids = getSelectedRideIds();
  const bar = document.getElementById("bulk-bar");
  if (!bar) return;
  if (ids.length > 0) {
    bar.style.display = "block";
    document.getElementById("bulk-count-label").textContent = `${ids.length} corrida(s) selecionada(s)`;
  } else {
    bar.style.display = "none";
  }
}

function openBulkBaixa() {
  const ids = getSelectedRideIds();
  if (!ids.length) return;
  openBaixaModal(ids, `${ids.length} corridas selecionadas`);
}

async function submitBulkEdit(e) {
  e.preventDefault();
  const ids = getSelectedRideIds();
  if (!ids.length) return;
  const field = document.getElementById("bulk-field").value;
  const value = document.getElementById("bulk-value").value;
  try {
    const res = await api("/api/corridas/massa", {
      method: "POST",
      body: JSON.stringify({ action: "update", ride_ids: ids, updates: { [field]: value } }),
    });
    closeModal("modal-bulk-edit");
    document.getElementById("bulk-value").value = "";
    showToast(`${res.affected} corrida(s) atualizada(s) em massa!`);
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function bulkDeleteRides() {
  const ids = getSelectedRideIds();
  if (!ids.length) return;
  if (!confirm(`Deseja realmente excluir ${ids.length} corrida(s) selecionada(s)?`)) return;
  try {
    const res = await api("/api/corridas/massa", {
      method: "POST",
      body: JSON.stringify({ action: "delete", ride_ids: ids }),
    });
    showToast(`${res.affected} corrida(s) excluída(s)!`);
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- Ajustes de Nomenclatura em Massa ---
async function loadNomenclatura() {
  const campo = document.getElementById("nom-campo").value;
  const busca = document.getElementById("nom-busca").value;
  const data = await api(`/api/nomenclatura?campo=${encodeURIComponent(campo)}&busca=${encodeURIComponent(busca)}`);
  const nomChkAll = document.getElementById("nom-check-all");
  if (nomChkAll) nomChkAll.checked = false;
  const tbody = document.getElementById("nomenclatura-tbody");
  if (!data.items.length) {
    tbody.innerHTML = '<tr><td colspan="3" style="text-align:center;color:#94a3b8;padding:24px;">Nenhum valor encontrado.</td></tr>';
    return;
  }
  tbody.innerHTML = data.items
    .map(
      (i) => `
      <tr>
        <td><input type="checkbox" class="nom-chk" value="${i.valor.replace(/"/g, "&quot;")}" /></td>
        <td><strong>${i.valor}</strong></td>
        <td>${i.qtd}</td>
      </tr>`
    )
    .join("");
}

function toggleAllNomenclatura(checked) {
  document.querySelectorAll(".nom-chk").forEach((c) => {
    c.checked = checked;
  });
}

async function renameSelectedNomenclatura() {
  const campo = document.getElementById("nom-campo").value;
  const novo = document.getElementById("nom-novo").value.trim();
  const antigos = Array.from(document.querySelectorAll(".nom-chk:checked")).map((c) => c.value);
  if (!antigos.length) {
    showToast("Selecione ao menos um valor na lista.", true);
    return;
  }
  if (!novo) {
    showToast("Digite o novo nome padronizado.", true);
    return;
  }
  if (!confirm(`Substituir ${antigos.length} valor(es) selecionado(s) por "${novo.toUpperCase()}"?`)) return;
  try {
    const res = await api("/api/nomenclatura/renomear", {
      method: "POST",
      body: JSON.stringify({ campo, valores_antigos: antigos, novo_valor: novo }),
    });
    showToast(`${res.updated} corrida(s) padronizada(s) para "${novo.toUpperCase()}"!`);
    document.getElementById("nom-novo").value = "";
    await loadNomenclatura();
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

function clearFilters() {
  document.getElementById("f-data-inicio").value = "";
  document.getElementById("f-data-fim").value = "";
  document.getElementById("f-status").value = "Todos";
  document.getElementById("f-motoboy").value = "";
  document.getElementById("f-cliente").value = "";
  document.getElementById("f-forma").value = "";
  document.getElementById("f-busca").value = "";
  loadRides(1);
}

function openRideModal(ride = null) {
  document.getElementById("modal-ride-title").textContent = ride ? "Editar Corrida" : "Nova Corrida";
  document.getElementById("ride-id").value = ride ? ride.id : "";
  document.getElementById("ride-data").value = ride ? ride.data : new Date().toISOString().slice(0, 10);
  document.getElementById("ride-valor").value = ride ? ride.valor : "";
  document.getElementById("ride-origem").value = ride ? ride.origem : "";
  document.getElementById("ride-destino").value = ride ? ride.destino : "";
  document.getElementById("ride-cliente").value = ride ? ride.cliente : "";
  document.getElementById("ride-destinatario").value = ride ? (ride.destinatario || "") : "";
  document.getElementById("ride-motoboy").value = ride ? ride.motoboy : "";
  document.getElementById("ride-forma").value = ride ? ride.forma_pagamento : (formasList[0]?.nome || "DINHEIRO");
  document.getElementById("ride-forma-baixa").value = ride ? (ride.forma_baixa || "") : "";
  document.getElementById("ride-obs").value = ride ? ride.observacao : "";
  if (ride) {
    document.getElementById("ride-status").value = ride.status;
  } else {
    onRidePaymentChange();
  }
  openModal("modal-ride");
}

function onRidePaymentChange() {
  const fpName = document.getElementById("ride-forma").value;
  const fp = formasList.find((f) => f.nome === fpName);
  document.getElementById("ride-status").value = fp && fp.gera_pendencia === "Sim" ? "Pendente" : "Pago";
}

function editRide(id) {
  const ride = currentRides.find((r) => r.id === id);
  if (ride) openRideModal(ride);
}

async function saveRide(e) {
  e.preventDefault();
  const id = document.getElementById("ride-id").value;
  const payload = {
    data: document.getElementById("ride-data").value,
    valor: parseFloat(document.getElementById("ride-valor").value),
    origem: document.getElementById("ride-origem").value,
    destino: document.getElementById("ride-destino").value,
    cliente: document.getElementById("ride-cliente").value,
    destinatario: document.getElementById("ride-destinatario").value,
    motoboy: document.getElementById("ride-motoboy").value,
    forma_pagamento: document.getElementById("ride-forma").value,
    forma_baixa: document.getElementById("ride-forma-baixa").value,
    status: document.getElementById("ride-status").value,
    observacao: document.getElementById("ride-obs").value,
  };
  try {
    if (id) {
      await api(`/api/corridas/${id}`, { method: "PUT", body: JSON.stringify(payload) });
      showToast("Corrida atualizada!");
    } else {
      await api("/api/corridas", { method: "POST", body: JSON.stringify(payload) });
      showToast("Corrida registrada!");
    }
    closeModal("modal-ride");
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function deleteRide(id) {
  if (!confirm("Deseja realmente excluir esta corrida?")) return;
  await api(`/api/corridas/${id}`, { method: "DELETE" });
  showToast("Corrida excluída.");
  await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
}

// --- Baixa ---
function openBaixaModal(ids, label) {
  pendingBaixaIds = ids;
  document.getElementById("baixa-summary").textContent = `Confirmar pagamento de ${ids.length} corrida(s) — ${label}`;
  document.getElementById("baixa-data").value = new Date().toISOString().slice(0, 10);
  openModal("modal-baixa");
}

async function confirmBaixa(e) {
  e.preventDefault();
  try {
    const res = await api("/api/corridas/baixa", {
      method: "POST",
      body: JSON.stringify({
        ride_ids: pendingBaixaIds,
        forma_baixa: document.getElementById("baixa-forma").value,
        data_baixa: document.getElementById("baixa-data").value,
      }),
    });
    closeModal("modal-baixa");
    showToast(`${res.settled} corrida(s) baixada(s) como Pago!`);
    await let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- Devedores ---
async function loadDebtors() {
  const q = document.getElementById("debtor-search").value;
  const data = await api(`/api/devedores?busca=${encodeURIComponent(q)}`);
  document.getElementById("deb-total").textContent = fmtBRL(data.total_geral);
  document.getElementById("deb-count").textContent = data.total_devedores;
  document.getElementById("nav-pending-badge").textContent = data.total_devedores;

  const tbody = document.getElementById("debtors-tbody");
  if (!data.items.length) {
    tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#94a3b8;padding:24px;">Nenhuma pendência em aberto!</td></tr>';
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (d) => `
      <tr class="row-pending">
        <td><strong>${d.devedor}</strong></td>
        <td>${d.qtd_pendentes}</td>
        <td>${fmtDateBR(d.data_mais_antiga)}</td>
        <td>${d.dias_atraso} dia(s)</td>
        <td><strong>${fmtBRL(d.valor_total)}</strong></td>
        <td class="actions-cell">
          <button class="btn btn-success btn-xs" onclick='openBaixaModal(${JSON.stringify(d.ride_ids)}, ${JSON.stringify(d.devedor)})'>
            Dar Baixa em Tudo
          </button>
          <button class="btn btn-secondary btn-xs" onclick='filterByDebtor(${JSON.stringify(d.devedor)})'>
            Ver Corridas
          </button>
          <button class="btn btn-primary btn-xs" onclick='openRelatorioFor(${JSON.stringify(d.devedor)})'>
            Relatório
          </button>
        </td>
      </tr>`
    )
    .join("");
}

function filterByDebtor(name) {
  goToTab("caixa", "corridas");
  document.getElementById("f-status").value = "Pendente";
  document.getElementById("f-busca").value = name;
  loadRides(1);
}

function openRelatorioFor(name) {
  document.getElementById("rel-cliente").value = name;
  document.getElementById("rel-status").value = "Pendente";
  goToTab("clientes", "relatorio");
}

let relatorioData = null;

async function loadRelatorioCliente() {
  const cli = document.getElementById("rel-cliente").value;
  const ini = document.getElementById("rel-data-inicio").value;
  const fim = document.getElementById("rel-data-fim").value;
  const st = document.getElementById("rel-status").value;

  const params = new URLSearchParams({
    cliente: cli,
    data_inicio: ini,
    data_fim: fim,
    status: st,
  });
  const data = await api(`/api/relatorio-cliente?${params.toString()}`);
  relatorioData = data;

  const dl = document.getElementById("rel-clientes-list");
  dl.innerHTML = data.clientes_sugeridos.map((c) => `<option value="${c}"></option>`).join("");

  document.getElementById("rel-qtd").textContent = data.summary.total_corridas;
  document.getElementById("rel-total").textContent = fmtBRL(data.summary.valor_total);
  document.getElementById("rel-pendente-info").textContent =
    data.summary.valor_pendente > 0 ? `Pendente: ${fmtBRL(data.summary.valor_pendente)}` : "Tudo pago";

  document.getElementById("rel-print-title").textContent = cli
    ? `Relatório de Corridas — ${cli.toUpperCase()}`
    : "Relatório de Corridas — Potência Express";
  document.getElementById("rel-print-sub").textContent =
    `Total: ${data.summary.total_corridas} corrida(s) • Valor: ${fmtBRL(data.summary.valor_total)}` +
    (ini || fim ? ` • Período: ${ini ? fmtDateBR(ini) : "..."} até ${fim ? fmtDateBR(fim) : "..."}` : "");

  const tbody = document.getElementById("relatorio-tbody");
  if (!data.items.length) {
    tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:#94a3b8;padding:24px;">Nenhuma corrida encontrada para este filtro.</td></tr>';
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (r) => `
      <tr class="${r.status === "Pendente" ? "row-pending" : ""}">
        <td class="nowrap">${fmtDateBR(r.data)}</td>
        <td><strong>${r.origem}</strong> → ${r.destino}</td>
        <td>${r.destinatario ? `<strong>${r.destinatario}</strong>` : '<span class="text-muted">-</span>'}</td>
        <td class="nowrap"><strong>${fmtBRL(r.valor)}</strong></td>
        <td><span class="status-badge ${r.status === "Pendente" ? "status-pendente" : "status-pago"}">${r.status}</span></td>
      </tr>`
    )
    .join("");
}

async function copyRelatorioWhatsApp() {
  if (!relatorioData || !relatorioData.items.length) {
    showToast("Gere um relatório com corridas primeiro.", true);
    return;
  }
  const cli = document.getElementById("rel-cliente").value.trim().toUpperCase() || "CLIENTE";
  const lines = [`*Relatório de Corridas — ${cli}*`, ""];
  relatorioData.items.forEach((r) => {
    const dest = r.destinatario ? ` | Dest: *${r.destinatario}*` : "";
    lines.push(`• ${fmtDateBR(r.data)} — ${r.origem} → ${r.destino}${dest} — *${fmtBRL(r.valor)}* (${r.status})`);
  });
  lines.push("");
  lines.push(`*Total (${relatorioData.summary.total_corridas} corridas): ${fmtBRL(relatorioData.summary.valor_total)}*`);
  if (relatorioData.summary.valor_pendente > 0) {
    lines.push(`*Em aberto: ${fmtBRL(relatorioData.summary.valor_pendente)}*`);
  }
  try {
    await navigator.clipboard.writeText(lines.join("\n"));
    showToast("Relatório copiado para o WhatsApp!");
  } catch {
    showToast("Não foi possível copiar automaticamente.", true);
  }
}

// --- Motoboys ---
async function loadMotoboys() {
  const params = new URLSearchParams({
    data_inicio: document.getElementById("mb-data-inicio").value,
    data_fim: document.getElementById("mb-data-fim").value,
  });
  const data = await api(`/api/motoboys?${params.toString()}`);
  const tbody = document.getElementById("motoboys-tbody");
  tbody.innerHTML = data.items
    .map(
      (m) => `
      <tr>
        <td><strong>${m.nome}</strong></td>
        <td>${m.telefone || "-"}</td>
        <td>${m.percentual_repasse}%</td>
        <td><strong>${m.total_corridas}</strong></td>
        <td>${fmtBRL(m.valor_bruto)}</td>
        <td>${fmtBRL(m.valor_motoboy)}</td>
        <td>${fmtBRL(m.valor_empresa)}</td>
        <td>${m.pendentes}</td>
        <td><span class="status-badge ${m.ativo === "Sim" ? "status-pago" : "status-pendente"}">${m.ativo === "Sim" ? "Ativo" : "Inativo"}</span></td>
        <td class="actions-cell">
          ${m.id ? `<button class="btn btn-secondary btn-xs" onclick='openMotoboyModal(${JSON.stringify(m)})'>Editar</button>` : `<button class="btn btn-primary btn-xs" onclick='openMotoboyModal({nome:${JSON.stringify(m.nome)}, percentual_repasse:75, ativo:"Sim"})'>Cadastrar</button>`}
        </td>
      </tr>`
    )
    .join("");
}

function openMotoboyModal(mb = null) {
  document.getElementById("modal-mb-title").textContent = mb?.id ? "Editar Motoboy" : "Cadastrar Motoboy";
  document.getElementById("mb-id").value = mb?.id || "";
  document.getElementById("mb-nome").value = mb?.nome || "";
  document.getElementById("mb-telefone").value = mb?.telefone || "";
  document.getElementById("mb-pct").value = mb?.percentual_repasse ?? 75;
  document.getElementById("mb-ativo").value = mb?.ativo || "Sim";
  openModal("modal-motoboy");
}

async function saveMotoboy(e) {
  e.preventDefault();
  const id = document.getElementById("mb-id").value;
  const payload = {
    nome: document.getElementById("mb-nome").value,
    telefone: document.getElementById("mb-telefone").value,
    percentual_repasse: parseFloat(document.getElementById("mb-pct").value),
    ativo: document.getElementById("mb-ativo").value,
  };
  try {
    if (id) {
      await api(`/api/motoboys/${id}`, { method: "PUT", body: JSON.stringify(payload) });
    } else {
      await api("/api/motoboys", { method: "POST", body: JSON.stringify(payload) });
    }
    closeModal("modal-motoboy");
    showToast("Motoboy salvo!");
    await loadRefs();
    await loadMotoboys();
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- Formas de Pagamento ---
async function loadFormas() {
  const data = await api("/api/formas-pagamento");
  const tbody = document.getElementById("formas-tbody");
  tbody.innerHTML = data.items
    .map(
      (f) => `
      <tr>
        <td><strong>${f.nome}</strong></td>
        <td>${f.gera_pendencia}</td>
        <td>${f.abate_fechamento || "Não"}</td>
        <td><span class="status-badge ${f.ativo === "Sim" ? "status-pago" : "status-pendente"}">${f.ativo}</span></td>
        <td>
          <button class="btn btn-secondary btn-xs" onclick='openFormaModal(${JSON.stringify(f)})'>Editar</button>
        </td>
      </tr>`
    )
    .join("");
}

function openFormaModal(fp = null) {
  document.getElementById("modal-fp-title").textContent = fp ? "Editar Forma de Pagamento" : "Nova Forma de Pagamento";
  document.getElementById("fp-id").value = fp?.id || "";
  document.getElementById("fp-nome").value = fp?.nome || "";
  document.getElementById("fp-pendencia").value = fp?.gera_pendencia || "Não";
  document.getElementById("fp-abate").value = fp?.abate_fechamento || "Não";
  document.getElementById("fp-ativo").value = fp?.ativo || "Sim";
  openModal("modal-forma");
}

async function saveForma(e) {
  e.preventDefault();
  const id = document.getElementById("fp-id").value;
  const payload = {
    nome: document.getElementById("fp-nome").value,
    gera_pendencia: document.getElementById("fp-pendencia").value,
    abate_fechamento: document.getElementById("fp-abate").value,
    ativo: document.getElementById("fp-ativo").value,
  };
  try {
    if (id) {
      await api(`/api/formas-pagamento/${id}`, { method: "PUT", body: JSON.stringify(payload) });
    } else {
      await api("/api/formas-pagamento", { method: "POST", body: JSON.stringify(payload) });
    }
    closeModal("modal-forma");
    showToast("Forma de pagamento salva!");
    await loadRefs();
    await loadFormas();
  } catch (err) {
    showToast(err.message, true);
  }
}

let dashPreset = "hoje";

function setDashPreset(preset) {
  dashPreset = preset;
  ["hoje", "mes", "tudo"].forEach((p) => {
    const b = document.getElementById(`dash-btn-${p}`);
    if (b) b.classList.toggle("active", p === preset);
  });
  loadDashboard();
}

async function loadDashboard() {
  const today = new Date();
  const fmt = (d) => d.toISOString().slice(0, 10);
  let ini = "";
  let fim = "";
  if (dashPreset === "hoje") {
    ini = fmt(today);
    fim = fmt(today);
  } else if (dashPreset === "mes") {
    ini = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-01`;
    fim = fmt(today);
  }

  const [ridesRes, debRes, mbRes, acRes] = await Promise.all([
    api(`/api/corridas?per_page=10&data_inicio=${ini}&data_fim=${fim}`),
    api("/api/devedores"),
    api(`/api/motoboys?data_inicio=${ini}&data_fim=${fim}`),
    api(`/api/motoboys/acerto?data_inicio=${ini}&data_fim=${fim}&repasse_status=Pendente`),
  ]);

  document.getElementById("dash-bruto").textContent = fmtBRL(ridesRes.summary.total_valor);
  document.getElementById("dash-corridas").textContent = `${ridesRes.summary.total_corridas} corrida(s)`;
  document.getElementById("dash-empresa").textContent = fmtBRL(ridesRes.summary.total_empresa);
  document.getElementById("dash-motoboys").textContent = fmtBRL(ridesRes.summary.total_motoboy);
  document.getElementById("dash-receber").textContent = fmtBRL(debRes.total_geral);
  document.getElementById("dash-devedores-qtd").textContent = `${debRes.total_devedores} devedor(es)`;
  document.getElementById("dash-pagar-moto").textContent = fmtBRL(acRes.summary.total_a_pagar);
  document.getElementById("dash-moto-pend-qtd").textContent = `${acRes.summary.qtd_motoboys_pendentes} motoboy(s)`;

  const topMb = document.getElementById("dash-top-motoboys");
  const activeMb = mbRes.items.filter((m) => m.total_corridas > 0).slice(0, 5);
  topMb.innerHTML = activeMb.length
    ? activeMb
        .map(
          (m) => `
        <div class="dash-list-item">
          <div>
            <strong>${m.nome}</strong>
            <div class="sub-line text-muted">${m.total_corridas} corrida(s)</div>
          </div>
          <div style="text-align:right;">
            <strong>${fmtBRL(m.valor_motoboy)}</strong>
            <div class="sub-line text-muted">Bruto: ${fmtBRL(m.valor_bruto)}</div>
          </div>
        </div>`
        )
        .join("")
    : '<p class="text-muted" style="font-size:13px;">Nenhuma corrida registrada neste período.</p>';

  const topDeb = document.getElementById("dash-top-devedores");
  const top5Deb = debRes.items.slice(0, 5);
  topDeb.innerHTML = top5Deb.length
    ? top5Deb
        .map(
          (d) => `
        <div class="dash-list-item">
          <div>
            <strong>${d.devedor}</strong>
            <div class="sub-line text-muted">${d.qtd_pendentes} pendente(s) • ${d.dias_atraso}d atraso</div>
          </div>
          <strong class="text-warning">${fmtBRL(d.valor_total)}</strong>
        </div>`
        )
        .join("")
    : '<p class="text-success" style="font-size:13px;">Nenhuma pendência em aberto!</p>';
}

async function refreshAll() {
  await loadStatus();
  await loadRefs();
  await loadRides(currentPage);
  await loadDebtors();
  await loadDashboard();
}

// --- Pagamento Motoboys (Acerto) ---
let acertoItems = [];
let currentAcertoItem = null;

function setAcertoPreset(preset) {
  const today = new Date();
  const fmt = (d) => d.toISOString().slice(0, 10);
  let ini = "";
  let fim = "";

  if (preset === "hoje") {
    ini = fmt(today);
    fim = fmt(today);
  } else if (preset === "ontem") {
    const y = new Date(today);
    y.setDate(y.getDate() - 1);
    ini = fmt(y);
    fim = fmt(y);
  } else if (preset === "7dias") {
    const d7 = new Date(today);
    d7.setDate(d7.getDate() - 6);
    ini = fmt(d7);
    fim = fmt(today);
  } else if (preset === "mes") {
    ini = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-01`;
    fim = fmt(today);
  }
  document.getElementById("ac-data-inicio").value = ini;
  document.getElementById("ac-data-fim").value = fim;
  loadAcerto();
}

async function loadAcerto() {
  const params = new URLSearchParams({
    data_inicio: document.getElementById("ac-data-inicio").value,
    data_fim: document.getElementById("ac-data-fim").value,
    repasse_status: document.getElementById("ac-repasse-status").value,
    motoboy: document.getElementById("ac-motoboy").value,
  });
  const data = await api(`/api/motoboys/acerto?${params.toString()}`);
  acertoItems = data.items;

  document.getElementById("ac-total-pagar").textContent = fmtBRL(data.summary.total_a_pagar);
  document.getElementById("ac-qtd-motoboys").textContent = `${data.summary.qtd_motoboys_pendentes} motoboy(s) a receber`;
  document.getElementById("ac-total-pago").textContent = fmtBRL(data.summary.total_ja_pago);
  document.getElementById("ac-qtd-corridas").textContent = data.summary.qtd_corridas;

  const tbody = document.getElementById("acerto-tbody");
  if (!data.items.length) {
    tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;color:#94a3b8;padding:24px;">Nenhuma corrida encontrada para este período/filtro.</td></tr>';
    return;
  }

  tbody.innerHTML = data.items
    .map(
      (item, idx) => `
      <tr class="${item.valor_a_pagar > 0 ? "row-pending" : ""}">
        <td><strong>${item.motoboy}</strong></td>
        <td>${item.qtd_corridas}</td>
        <td>${item.qtd_pendentes_repasse}</td>
        <td>${fmtBRL(item.valor_bruto)}</td>
        <td class="text-success">${fmtBRL(item.credito_repasse)}</td>
        <td class="text-danger">${item.abatimento_fechamento > 0 ? "-" + fmtBRL(item.abatimento_fechamento) : "R$ 0,00"}</td>
        <td><strong class="${item.valor_a_pagar > 0 ? "text-warning" : "text-success"}">${fmtBRL(item.valor_a_pagar)}</strong></td>
        <td>${fmtBRL(item.valor_ja_pago)}</td>
        <td class="actions-cell">
          <button class="btn btn-secondary btn-xs" onclick="openAcertoDetalhes(${idx})">
            Ver Corridas (${item.qtd_corridas})
          </button>
          ${
            item.qtd_pendentes_repasse > 0
              ? `<button class="btn btn-success btn-xs" onclick="payAllMotoboy(${idx})">Pagar Tudo (${fmtBRL(item.valor_a_pagar)})</button>`
              : ""
          }
        </td>
      </tr>`
    )
    .join("");
}

function openAcertoDetalhes(idx) {
  const item = acertoItems[idx];
  if (!item) return;
  currentAcertoItem = item;
  document.getElementById("modal-ac-title").textContent = `Acerto: ${item.motoboy}`;
  document.getElementById("modal-ac-sub").textContent = `${item.qtd_corridas} corrida(s) • Créditos: ${fmtBRL(item.credito_repasse)} • Abatimentos: -${fmtBRL(item.abatimento_fechamento)} • Líquido: ${fmtBRL(item.valor_a_pagar)}`;
  document.getElementById("ac-pay-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("ac-check-all").checked = true;

  const tbody = document.getElementById("acerto-detalhes-tbody");
  tbody.innerHTML = item.corridas
    .map((r) => {
      const isRepPend = (r.repasse_status || "Pendente") === "Pendente";
      const imp = r.impacto_fechamento ?? r.valor_motoboy;
      return `
      <tr class="${isRepPend ? "row-pending" : ""}">
        <td><input type="checkbox" class="ac-ride-chk" value="${r.id}" data-val="${imp}" ${isRepPend ? "checked" : ""} onchange="updateAcertoSelectedTotal()" /></td>
        <td class="nowrap">${fmtDateBR(r.data)}</td>
        <td><strong>${r.origem}</strong> → ${r.destino}</td>
        <td>${r.cliente || "-"}</td>
        <td class="nowrap">${fmtBRL(r.valor)}</td>
        <td>${r.forma_pagamento}${r.forma_baixa ? `<div class="sub-line text-success">→ ${r.forma_baixa}</div>` : ""}</td>
        <td class="nowrap"><strong class="${imp < 0 ? "text-danger" : "text-success"}">${imp < 0 ? "-" + fmtBRL(Math.abs(imp)) : fmtBRL(imp)}</strong></td>
        <td>
          <span class="status-badge ${isRepPend ? "status-pendente" : "status-pago"}">Rep: ${r.repasse_status || "Pendente"}</span>
          <div class="sub-line text-muted">Cli: ${r.status}</div>
        </td>
      </tr>`;
    })
    .join("");

  updateAcertoSelectedTotal();
  openModal("modal-acerto-detalhes");
}

function toggleAllAcertoRides(checked) {
  document.querySelectorAll(".ac-ride-chk").forEach((chk) => {
    chk.checked = checked;
  });
  updateAcertoSelectedTotal();
}

function updateAcertoSelectedTotal() {
  let total = 0;
  document.querySelectorAll(".ac-ride-chk:checked").forEach((chk) => {
    total += parseFloat(chk.dataset.val || 0);
  });
  document.getElementById("ac-selected-total").textContent = `Selecionado: ${fmtBRL(total)}`;
}

async function paySelectedAcertoRides() {
  const ids = Array.from(document.querySelectorAll(".ac-ride-chk:checked")).map((c) => c.value);
  if (!ids.length) {
    showToast("Selecione ao menos uma corrida.", true);
    return;
  }
  const dt = document.getElementById("ac-pay-date").value || new Date().toISOString().slice(0, 10);
  try {
    const res = await api("/api/motoboys/acerto", {
      method: "POST",
      body: JSON.stringify({ ride_ids: ids, data_repasse: dt, repasse_status: "Pago" }),
    });
    closeModal("modal-acerto-detalhes");
    showToast(`Pagamento registrado para ${res.updated} corrida(s)!`);
    await loadAcerto();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function payAllMotoboy(idx) {
  const item = acertoItems[idx];
  if (!item || !item.pendente_ride_ids.length) return;
  if (!confirm(`Confirmar pagamento de ${fmtBRL(item.valor_a_pagar)} para ${item.motoboy} (${item.pendente_ride_ids.length} corridas)?`)) return;
  try {
    const res = await api("/api/motoboys/acerto", {
      method: "POST",
      body: JSON.stringify({
        ride_ids: item.pendente_ride_ids,
        data_repasse: new Date().toISOString().slice(0, 10),
        repasse_status: "Pago",
      }),
    });
    showToast(`Pago ${fmtBRL(item.valor_a_pagar)} para ${item.motoboy} (${res.updated} corridas)!`);
    await loadAcerto();
  } catch (err) {
    showToast(err.message, true);
  }
}

let latestUpdateUrl = "";

async function checkUpdates(silent = true) {
  const statusEl = document.getElementById("update-status-text");
  const cfgBtn = document.getElementById("btn-cfg-update");
  const banner = document.getElementById("update-banner");
  try {
    const res = await api("/api/atualizacoes/verificar");
    if (res.update_available && res.download_url) {
      latestUpdateUrl = res.download_url;
      if (banner) {
        banner.style.display = "block";
        document.getElementById("update-banner-title").textContent = `Atualização v${res.latest_version} disponível!`;
        document.getElementById("update-banner-notes").textContent = res.release_notes || "Clique para baixar e reiniciar automaticamente.";
      }
      if (cfgBtn) cfgBtn.style.display = "inline-flex";
      if (statusEl) statusEl.textContent = `Nova versão v${res.latest_version} disponível (atual: v${res.current_version}).`;
    } else {
      if (statusEl) {
        statusEl.textContent = res.offline
          ? `Sem internet no momento (versão atual: v${res.current_version}).`
          : `Você já está na versão mais recente (v${res.current_version}).`;
      }
      if (!silent) showToast(res.offline ? "Sem conexão com a internet." : "Sistema já está atualizado!");
    }
  } catch (err) {
    if (!silent) showToast(err.message, true);
  }
}

async function applyUpdate() {
  if (!latestUpdateUrl) return;
  if (!confirm("O aplicativo vai baixar a nova versão e reiniciar automaticamente. Continuar?")) return;
  showToast("Baixando atualização... aguarde.");
  try {
    await api("/api/atualizacoes/aplicar", {
      method: "POST",
      body: JSON.stringify({ download_url: latestUpdateUrl }),
    });
    showToast("Atualização baixada! Reiniciando aplicativo...");
    setTimeout(() => location.reload(), 4500);
  } catch (err) {
    showToast(err.message, true);
  }
}

refreshAll();
checkUpdates(true);
