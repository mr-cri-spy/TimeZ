const $ = (id) => document.getElementById(id);
const state = {
  token: sessionStorage.getItem("timez_token"),
  refreshToken: sessionStorage.getItem("timez_refresh_token"),
  refreshPromise: null,
  authGeneration: 0,
  workspaceGeneration: 0,
  inviteTokens: {},
  pendingInviteToken: localStorage.getItem("timez_pending_invite"),
  user: null,
  workspaces: [],
  workspaceId: null,
  projects: [],
  projectId: null,
  workspaceRole: "member",
  forecasts: [],
  forecastId: null,
  draftTasks: [],
  registerMode: false,
  resetToken: null,
  mfaRecoveryCodes: [],
};

function readCookie(name) {
  const prefix = `${name}=`;
  const item = document.cookie.split("; ").find((value) => value.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : "";
}

function csrfHeaders(headers = {}) {
  const token = readCookie("timez_csrf");
  return token ? { ...headers, "X-TimeZ-CSRF": token } : headers;
}

async function refreshBrowserSession() {
  const refresh = async () => fetch("/v1/auth/cookie/refresh", {
    method: "POST", headers: csrfHeaders({ Accept: "application/json" }),
    credentials: "same-origin",
  });
  if (navigator.locks?.request) {
    return navigator.locks.request("timez-browser-session-refresh", refresh);
  }
  return refresh();
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => el.classList.remove("show"), 2600);
}

function setError(id, message = "") {
  $(id).textContent = message;
}

async function api(path, options = {}, allowRefresh = true) {
  const authGeneration = state.authGeneration;
  const requestToken = state.token;
  const headers = csrfHeaders({ Accept: "application/json", ...(options.headers || {}) });
  if (requestToken) headers.Authorization = `Bearer ${requestToken}`;
  if (options.body) {
    headers["Content-Type"] = "application/json";
    if (typeof options.body !== "string") options.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, {
    ...options, headers, credentials: "same-origin",
  });
  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (response.status === 401 && authGeneration !== state.authGeneration) {
    const stale = new Error("Authentication changed; retry this action.");
    stale.status = 401;
    throw stale;
  }
  const legacyRefresh = Boolean(state.refreshToken);
  const cookieRefresh = !legacyRefresh && Boolean(readCookie("timez_csrf"));
  const skipRefresh = new Set([
    "/v1/auth/token", "/v1/auth/refresh", "/v1/auth/cookie/login",
    "/v1/auth/cookie/refresh", "/v1/auth/cookie/logout",
    "/v1/auth/verify-email", "/v1/auth/resend-verification",
    "/v1/auth/forgot-password", "/v1/auth/reset-password",
  ]);
  if (response.status === 401 && allowRefresh && (legacyRefresh || cookieRefresh) &&
      !skipRefresh.has(path)) {
    const refreshToken = state.refreshToken;
    try {
      if (!state.refreshPromise || state.refreshPromise.generation !== authGeneration) {
        const promise = (async () => {
          if (legacyRefresh) {
            const refreshed = await fetch("/v1/auth/refresh", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ refresh_token: refreshToken }),
              credentials: "same-origin",
            });
            if (!refreshed.ok) throw new Error("Refresh rejected");
            const pair = await refreshed.json();
            if (state.authGeneration !== authGeneration || state.refreshToken !== refreshToken) {
              throw new Error("Authentication changed during refresh");
            }
            state.token = pair.access_token;
            state.refreshToken = pair.refresh_token;
            sessionStorage.setItem("timez_token", state.token);
            sessionStorage.setItem("timez_refresh_token", state.refreshToken);
          } else {
            const refreshed = await refreshBrowserSession();
            if (!refreshed.ok) throw new Error("Browser refresh rejected");
            if (state.authGeneration !== authGeneration) {
              throw new Error("Authentication changed during refresh");
            }
          }
        })();
        state.refreshPromise = { generation: authGeneration, promise };
      }
      const pending = state.refreshPromise;
      await pending.promise;
      if (state.authGeneration !== authGeneration) throw new Error("Authentication changed");
      return api(path, options, false);
    } catch {
      if (state.authGeneration === authGeneration) await signOut(false, false);
      throw new Error("Your session expired or changed. Please sign in again.");
    } finally {
      if (state.refreshPromise?.generation === authGeneration) state.refreshPromise = null;
    }
  }
  if (!response.ok) {
    if (response.status === 401 && state.token && state.authGeneration === authGeneration) {
      await signOut(false, false);
    }
    const detail = payload?.detail;
    const error = new Error(
      typeof detail === "string" ? detail : `Request failed (${response.status})`,
    );
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showApp() {
  $("auth-screen").classList.add("hidden");
  $("app-shell").classList.remove("hidden");
}

function showAuth() {
  $("app-shell").classList.add("hidden");
  $("auth-screen").classList.remove("hidden");
}

async function signOut(showMessage = true, revoke = true) {
  const accessToken = state.token;
  const refreshToken = state.refreshToken;
  const cookieMode = Boolean(readCookie("timez_csrf"));
  state.authGeneration += 1;
  const generation = state.authGeneration;
  state.refreshPromise = null;
  let revoked = !revoke;
  if (cookieMode) {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch("/v1/auth/cookie/logout", {
        method: "POST", headers: csrfHeaders(),
        credentials: "same-origin", signal: controller.signal,
      });
      revoked = response.status === 204;
    } catch {
      revoked = false;
    } finally {
      window.clearTimeout(timeout);
    }
  } else if (revoke && (accessToken || refreshToken)) {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    try {
      let token = accessToken;
      if (!token && refreshToken) {
        const refreshed = await fetch("/v1/auth/refresh", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
          credentials: "same-origin", signal: controller.signal,
        });
        if (refreshed.ok) token = (await refreshed.json()).access_token;
      }
      const response = token ? await fetch("/v1/auth/logout", {
        method: "POST", headers: { Authorization: `Bearer ${token}` },
        credentials: "same-origin", signal: controller.signal,
      }) : null;
      revoked = response?.status === 204;
    } catch {
      revoked = false;
    } finally {
      window.clearTimeout(timeout);
    }
  } else {
    revoked = true;
  }
  if (state.authGeneration !== generation) return false;
  if (!revoked) {
    if (showMessage) {
      toast("Server logout was not confirmed. Your session is still active; retry logout when the connection is restored.");
    }
    return false;
  }
  state.token = null;
  state.refreshToken = null;
  state.inviteTokens = {};
  state.workspaceGeneration += 1;
  state.workspaceId = null;
  state.workspaceRole = "member";
  sessionStorage.removeItem("timez_token");
  sessionStorage.removeItem("timez_refresh_token");
  showAuth();
  if (showMessage) toast("Signed out; server session revoked.");
  return true;
}

function setAuthMode(register) {
  state.registerMode = register;
  state.resetToken = null;
  $("auth-form").classList.remove("hidden");
  $("reset-password-form").classList.add("hidden");
  $("auth-switch-row").classList.remove("hidden");
  $("auth-links").classList.remove("hidden");
  $("mfa-login-field").classList.toggle("hidden", register);
  $("auth-submit").textContent = register ? "Create account" : "Sign in";
  $("auth-switch-copy").textContent = register ? "Already have an account?" : "New to TimeZ?";
  $("auth-switch").textContent = register ? "Sign in" : "Create account";
  $("auth-password").autocomplete = register ? "new-password" : "current-password";
  $("auth-forgot").classList.toggle("hidden", register);
}

function option(select, value, label) {
  const node = document.createElement("option");
  node.value = value;
  node.textContent = label;
  select.append(node);
}

function clearSelect(select, label) {
  select.replaceChildren();
  option(select, "", label);
}

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function createNode(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function loadWorkspaces() {
  state.workspaces = await api("/v1/workspaces");
  const select = $("workspace-select");
  clearSelect(select, "Choose workspace");
  state.workspaces.forEach((workspace) => option(select, workspace.id, workspace.name));
  if (!state.workspaces.length && state.pendingInviteToken) return;
  if (!state.workspaces.length) {
    const name = window.prompt("Create your first TimeZ workspace:");
    if (name?.trim()) {
      const created = await api("/v1/workspaces", { method: "POST", body: { name } });
      state.workspaces = [created];
      clearSelect(select, "Choose workspace");
      option(select, created.id, created.name);
    }
  }
  if (state.workspaces.length) {
    state.workspaceId = state.workspaces[0].id;
    select.value = state.workspaceId;
    await loadWorkspace();
  }
}

async function acceptPendingInvite() {
  const token = state.pendingInviteToken;
  if (!token || !state.user) return;
  const authGeneration = state.authGeneration;
  const existingWorkspaceIds = new Set(state.workspaces.map((workspace) => workspace.id));
  try {
    const accepted = await api("/v1/invites/accept", {
      method: "POST", body: { token },
    });
    if (authGeneration !== state.authGeneration || state.pendingInviteToken !== token) return;
    state.pendingInviteToken = null;
    localStorage.removeItem("timez_pending_invite");
    state.workspaces = await api("/v1/workspaces");
    if (authGeneration !== state.authGeneration) return;
    clearSelect($("workspace-select"), "Choose workspace");
    state.workspaces.forEach((workspace) => option($("workspace-select"), workspace.id, workspace.name));
    const joined = state.workspaces.find((workspace) => workspace.id === accepted.workspace_id);
    if (joined) {
      state.workspaceId = joined.id;
      $("workspace-select").value = joined.id;
      await loadWorkspace();
    }
    toast("Workspace invitation accepted");
  } catch (error) {
    if (authGeneration !== state.authGeneration) return;
    if (error.status === 403) {
      toast("This invitation is for a different email. Sign out and sign in with the invited email address.");
    } else if (error.status === 409) {
      state.pendingInviteToken = null;
      localStorage.removeItem("timez_pending_invite");
      try {
        state.workspaces = await api("/v1/workspaces");
        clearSelect($("workspace-select"), "Choose workspace");
        state.workspaces.forEach((workspace) => option($("workspace-select"), workspace.id, workspace.name));
        const newlyJoined = state.workspaces.find((workspace) => !existingWorkspaceIds.has(workspace.id));
        if (newlyJoined) {
          state.workspaceId = newlyJoined.id;
          $("workspace-select").value = newlyJoined.id;
          await loadWorkspace();
          toast("Workspace invitation accepted in another tab");
        } else {
          toast("This invitation was already used or you are already a workspace member.");
        }
      } catch { toast("Invitation status could not be refreshed. Reload the dashboard."); }
    } else if ([404, 410].includes(error.status)) {
      state.pendingInviteToken = null;
      localStorage.removeItem("timez_pending_invite");
      setError("auth-error", error.message);
    } else {
      toast("Invitation acceptance could not complete. It will be retried after your next sign-in.");
    }
  }
}

async function loadWorkspace() {
  state.workspaceId = $("workspace-select").value || state.workspaceId;
  state.workspaceGeneration += 1;
  const role = state.workspaces.find((workspace) => workspace.id === state.workspaceId)?.role;
  state.workspaceRole = role || "member";
  $("workspace-role").textContent = state.workspaceRole === "owner" ? "Workspace owner" :
    state.workspaceRole === "admin" ? "Workspace admin" : "Workspace member";
  $("team-role-label").textContent = state.workspaceRole;
  applyRoleControls();
  $("member-list").replaceChildren();
  $("invite-list").replaceChildren();
  renderInviteToken();
  state.projectId = null;
  state.forecastId = null;
  await loadProjects();
  await Promise.all([loadCalibration(), loadAudit(), loadTeam()]);
}

async function loadProjects() {
  const workspaceId = state.workspaceId;
  const generation = state.workspaceGeneration;
  state.projects = await api(`/v1/workspaces/${workspaceId}/projects`);
  if (state.workspaceId !== workspaceId || state.workspaceGeneration !== generation) return;
  $("metric-projects").textContent = state.projects.length;
  $("project-count").textContent = state.projects.length;
  const list = $("project-list");
  list.replaceChildren();
  const forecastProject = $("forecast-project");
  clearSelect(forecastProject, "Choose a project");
  if (!state.projects.length) {
    list.textContent = "Create a project to start forecasting.";
    clearForecasts();
    applyRoleControls();
    return;
  }
  state.projects.forEach((project) => {
    option(forecastProject, project.id, project.name);
    const row = createNode("div", "project-row");
    row.append(createNode("span", "project-dot"));
    const info = createNode("div");
    info.append(createNode("strong", "", project.name));
    info.append(createNode("small", "", `Created ${dateLabel(project.created_at)}`));
    const open = createNode("button", "secondary", "Open");
    open.type = "button";
    open.addEventListener("click", () => {
      forecastProject.value = project.id;
      selectProject(project.id);
      document.getElementById("forecasts").scrollIntoView({ behavior: "smooth" });
    });
    row.append(info, open);
    list.append(row);
  });
  state.projectId = state.projects[0].id;
  forecastProject.value = state.projectId;
  await loadForecasts();
  applyRoleControls();
}

function clearForecasts() {
  state.forecasts = [];
  state.forecastId = null;
  $("metric-forecasts").textContent = "0";
  $("metric-actuals").textContent = "0";
  $("forecast-context").textContent = "Select a project";
  $("forecast-table").replaceChildren();
  $("forecast-table").append(createEmptyRow(5, "No forecasts yet."));
  clearSelect($("actual-forecast"), "Choose forecast");
  clearSelect($("actual-task"), "Choose task");
}

function createEmptyRow(span, message) {
  const row = document.createElement("tr");
  const cell = createNode("td", "empty-state", message);
  cell.colSpan = span;
  row.append(cell);
  return row;
}

async function selectProject(projectId) {
  state.projectId = projectId;
  $("forecast-project").value = projectId;
  await loadForecasts();
  applyRoleControls();
}

async function loadForecasts() {
  if (!state.projectId) return clearForecasts();
  state.forecasts = await api(
    `/v1/workspaces/${state.workspaceId}/projects/${state.projectId}/forecasts`
  );
  $("metric-forecasts").textContent = state.forecasts.length;
  $("forecast-context").textContent = state.projects.find((p) => p.id === state.projectId)?.name || "";
  const table = $("forecast-table");
  table.replaceChildren();
  if (!state.forecasts.length) table.append(createEmptyRow(5, "No forecasts for this project yet."));
  state.forecasts.forEach((forecast) => {
    const row = document.createElement("tr");
    const name = createNode("td", "", dateLabel(forecast.created_at));
    const tasks = createNode("td", "", forecast.tasks.length);
    const hours = createNode("td", "", `${forecast.estimate.expected_hours} h`);
    const risk = createNode("td", "", forecast.estimate.risk_level);
    const actionCell = document.createElement("td");
    const action = createNode("button", "table-action", state.forecastId === forecast.id ? "Selected" : "Inspect");
    action.type = "button";
    action.addEventListener("click", () => selectForecast(forecast.id));
    actionCell.append(action);
    row.append(name, tasks, hours, risk, actionCell);
    table.append(row);
  });
  const actualSelect = $("actual-forecast");
  clearSelect(actualSelect, "Choose forecast");
  state.forecasts.forEach((forecast) => {
    option(actualSelect, forecast.id,
      `${dateLabel(forecast.created_at)} · ${forecast.estimate.expected_hours}h`);
  });
  if (state.forecasts.length) {
    const selected = state.forecasts.find((f) => f.id === state.forecastId) || state.forecasts[0];
    await selectForecast(selected.id);
  } else {
    state.forecastId = null;
    clearSelect($("actual-task"), "Choose task");
    $("actual-list").replaceChildren();
  }
  await updateActualCount();
}

async function selectForecast(forecastId) {
  state.forecastId = forecastId;
  $("actual-forecast").value = forecastId;
  const forecast = state.forecasts.find((item) => item.id === forecastId);
  clearSelect($("actual-task"), "Choose task");
  if (forecast) forecast.tasks.forEach((task) => option($("actual-task"), task.name, task.name));
  await loadActuals();
  const table = $("forecast-table");
  table.querySelectorAll(".table-action").forEach((button) => {
    button.textContent = button.closest("tr")?.firstChild?.textContent ===
      dateLabel(forecast?.created_at) ? "Selected" : "Inspect";
  });
}

async function loadActuals() {
  if (!state.forecastId) return;
  const rows = await api(
    `/v1/workspaces/${state.workspaceId}/projects/${state.projectId}/forecasts/${state.forecastId}/actuals`
  );
  const list = $("actual-list");
  list.replaceChildren();
  if (!rows.length) {
    list.append(createNode("p", "muted small-note", "No actual effort recorded for this forecast yet."));
    return;
  }
  list.append(createNode("p", "eyebrow", "RECENT ACTUALS"));
  rows.slice(0, 4).forEach((actual) => {
    const row = createNode("div", "actual-row");
    const left = createNode("div");
    left.append(createNode("strong", "", actual.task_name));
    left.append(createNode("small", "", dateLabel(actual.recorded_at)));
    row.append(left, createNode("b", "", `${actual.actual_hours}h`));
    list.append(row);
  });
}

async function updateActualCount() {
  let total = 0;
  for (const forecast of state.forecasts) {
    const rows = await api(
      `/v1/workspaces/${state.workspaceId}/projects/${state.projectId}/forecasts/${forecast.id}/actuals`
    );
    total += rows.length;
  }
  $("metric-actuals").textContent = total;
}

async function loadCalibration() {
  const data = await api(`/v1/workspaces/${state.workspaceId}/calibration`);
  $("metric-samples").textContent = data.sample_count ?? 0;
  $("metric-mape").textContent = data.mean_absolute_percentage_error == null
    ? "—" : `${(data.mean_absolute_percentage_error * 100).toFixed(1)}%`;
  $("metric-bias").textContent = data.mean_signed_percentage_error == null
    ? "—" : `${data.mean_signed_percentage_error > 0 ? "+" : ""}${(data.mean_signed_percentage_error * 100).toFixed(1)}%`;
  $("metric-coverage").textContent = data.interval_coverage_90 == null
    ? "—" : `${(data.interval_coverage_90 * 100).toFixed(0)}%`;
  $("metric-evidence").textContent = data.evidence_completeness_score == null
    ? "—" : `${(data.evidence_completeness_score * 100).toFixed(0)}%`;
  $("calibration-status").textContent = data.sample_count >= 8
    ? "Exploratory sample available" : data.sample_count
      ? "Early evidence · small sample" : "Waiting for evidence";
  $("calibration-warning").textContent = data.warning ||
    "Record actual effort against a forecast to begin measuring calibration.";
}

async function loadAudit() {
  const list = $("audit-list");
  list.replaceChildren();
  try {
    const events = await api(`/v1/workspaces/${state.workspaceId}/audit-events`);
    if (!events.length) {
      list.textContent = "No audit events recorded yet.";
      return;
    }
    events.forEach((event) => {
      const row = createNode("div", "audit-row");
      row.append(createNode("span", "audit-marker"));
      const info = createNode("div");
      info.append(createNode("strong", "", event.action.replaceAll(".", " ")));
      const detail = event.details?.name || event.details?.task_name ||
        event.details?.project_id || event.resource_id;
      info.append(createNode("small", "", `${event.resource_type} · ${detail}`));
      row.append(info, createNode("time", "", dateLabel(event.created_at)));
      list.append(row);
    });
  } catch (error) {
    list.textContent = error.status === 403
      ? "Audit trail is available to workspace owners only."
      : "Audit trail is unavailable for this workspace.";
  }
}

function applyRoleControls() {
  const canWrite = ["owner", "admin"].includes(state.workspaceRole);
  $("project-form").classList.toggle("hidden", !canWrite);
  $("add-task").disabled = !canWrite;
  $("save-forecast").disabled = !canWrite || !state.draftTasks.length || !state.projectId;
  $("save-actual").disabled = !canWrite;
}

function renderInviteToken() {
  const canManage = ["owner", "admin"].includes(state.workspaceRole);
  const invite = canManage ? state.inviteTokens[state.workspaceId] : null;
  const box = $("invite-result");
  box.replaceChildren();
  box.classList.toggle("hidden", !invite);
  if (!invite) return;
  if (invite.delivery_status === "sent" || !invite.token) {
    box.append(createNode("p", "", `Invitation email sent to ${invite.email}. The raw invitation token is not exposed after successful delivery.`));
  } else {
    box.append(createNode("p", "", "Email delivery was unavailable. Copy this one-time invitation token and share it through a trusted channel."));
    const row = createNode("div", "invite-token-row");
    const input = document.createElement("input");
    input.readOnly = true;
    input.value = invite.token;
    input.setAttribute("aria-label", "Invite token");
    const copy = createNode("button", "secondary", "Copy");
    copy.type = "button";
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(invite.token); toast("Invite token copied"); }
      catch { input.select(); toast("Select and copy the token"); }
    });
    row.append(input, copy);
    box.append(row);
    const linkRow = createNode("div", "invite-token-row");
    const linkInput = document.createElement("input");
    linkInput.readOnly = true;
    linkInput.value = `${window.location.origin}${window.location.pathname}${window.location.search}#accept_invite=${encodeURIComponent(invite.token)}`;
    linkInput.setAttribute("aria-label", "Shareable invitation link");
    const copyLink = createNode("button", "secondary", "Copy link");
    copyLink.type = "button";
    copyLink.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(linkInput.value); toast("Invitation link copied"); }
      catch { linkInput.select(); toast("Select and copy the invitation link"); }
    });
    linkRow.append(linkInput, copyLink);
    box.append(linkRow);
  }
  const dismiss = createNode("button", "secondary", "Dismiss");
  dismiss.type = "button";
  dismiss.addEventListener("click", () => {
    delete state.inviteTokens[state.workspaceId];
    renderInviteToken();
  });
  box.append(dismiss);
}

async function loadTeam() {
  const workspaceId = state.workspaceId;
  const workspaceGeneration = state.workspaceGeneration;
  const canManage = ["owner", "admin"].includes(state.workspaceRole);
  $("invite-form").classList.toggle("hidden", !canManage);
  renderInviteToken();
  $("member-list").replaceChildren();
  $("invite-list").replaceChildren();
  $("team-error").textContent = "";
  if (!canManage) {
    $("member-list").textContent = "Only workspace owners and admins can view team members.";
    $("invite-list").textContent = "Pending invitations are restricted to workspace owners and admins.";
    return;
  }
  const roleSelect = $("invite-role");
  clearSelect(roleSelect, "Choose invite role");
  option(roleSelect, "member", "Member · read-only");
  if (state.workspaceRole === "owner") option(roleSelect, "admin", "Admin · manage work");
  roleSelect.value = "member";
  try {
    const [members, invites] = await Promise.all([
      api(`/v1/workspaces/${workspaceId}/members`),
      api(`/v1/workspaces/${workspaceId}/invites`),
    ]);
    if (state.workspaceId !== workspaceId || state.workspaceGeneration !== workspaceGeneration) return;
    if (!members.length) $("member-list").textContent = "No workspace members found.";
    members.forEach((member) => {
      const row = createNode("div", "team-row");
      const person = createNode("div", "team-person");
      person.append(createNode("strong", "", member.email));
      person.append(createNode("small", "", `${member.role} · joined ${dateLabel(member.created_at)}`));
      row.append(person);
      if (state.workspaceRole === "owner" && member.role !== "owner") {
        const select = document.createElement("select");
        option(select, "member", "Member");
        option(select, "admin", "Admin");
        select.value = member.role;
        select.setAttribute("aria-label", `Role for ${member.email}`);
        select.addEventListener("change", async () => {
          try {
            await api(`/v1/workspaces/${workspaceId}/members/${member.user_id}`, {
              method: "PATCH", body: { role: select.value },
            });
            toast("Member role updated");
            await loadTeam();
            await loadAudit();
          } catch (error) { toast(error.message); }
        });
        row.append(select);
      }
      const canRemove = member.role === "member" ||
        (state.workspaceRole === "owner" && member.role === "admin");
      if (canRemove) {
        const remove = createNode("button", "secondary", "Remove");
        remove.type = "button";
        remove.addEventListener("click", async () => {
          if (!window.confirm(`Remove ${member.email} from this workspace?`)) return;
          try {
            await api(`/v1/workspaces/${workspaceId}/members/${member.user_id}`,
              { method: "DELETE" });
            await loadTeam();
            await loadAudit();
            toast("Member removed");
          } catch (error) { toast(error.message); }
        });
        row.append(remove);
      }
      $("member-list").append(row);
    });
    if (!invites.length) $("invite-list").textContent = "No pending invitations.";
    invites.forEach((invite) => {
      const row = createNode("div", "team-row");
      const person = createNode("div", "team-person");
      person.append(createNode("strong", "", invite.email));
      person.append(createNode("small", "", `${invite.role} · email ${invite.delivery_status} · expires ${dateLabel(invite.expires_at)}`));
      if (state.workspaceRole === "owner" || invite.role !== "admin") {
        const resend = createNode("button", "secondary", "Resend");
        resend.type = "button";
        resend.addEventListener("click", async () => {
          try {
            const updated = await api(`/v1/workspaces/${workspaceId}/invites/${invite.id}/resend`,
              { method: "POST" });
            state.inviteTokens[workspaceId] = updated;
            renderInviteToken();
            await loadTeam();
            renderInviteToken();
            await loadAudit();
            toast(updated.delivery_status === "sent" ? "Invitation email resent" : "New manual invite token created");
          } catch (error) { toast(error.message); }
        });
        row.append(resend);
      }
      const revoke = createNode("button", "secondary", "Revoke");
      revoke.type = "button";
      revoke.addEventListener("click", async () => {
        try {
          await api(`/v1/workspaces/${workspaceId}/invites/${invite.id}`,
            { method: "DELETE" });
          await loadTeam();
          await loadAudit();
          toast("Invitation revoked");
        } catch (error) { toast(error.message); }
      });
      row.append(person, revoke);
      $("invite-list").append(row);
    });
  } catch (error) {
    if (state.workspaceId !== workspaceId || state.workspaceGeneration !== workspaceGeneration) return;
    $("member-list").textContent = error.status === 403
      ? "Team management is restricted to workspace owners and admins."
      : "Team information is unavailable."; 
  }
}



async function loadSecurity() {
  const authGeneration = state.authGeneration;
  $("email-verification-status").textContent = state.user?.email_verified
    ? "Email verified" : "Email unverified";
  const mfaEnabled = Boolean(state.user?.mfa_enabled);
  $("mfa-status").textContent = mfaEnabled ? "Enabled" : "Disabled";
  $("mfa-enroll-form").classList.toggle("hidden", mfaEnabled);
  $("mfa-recovery-form").classList.toggle("hidden", !mfaEnabled);
  $("mfa-disable-form").classList.toggle("hidden", !mfaEnabled);
  $("mfa-enrollment").classList.add("hidden");
  $("mfa-secret").textContent = "";
  $("mfa-otpauth-link").removeAttribute("href");
  $("mfa-recovery-codes").classList.add("hidden");
  $("mfa-error").textContent = "";
  state.mfaRecoveryCodes = [];
  $("session-list").replaceChildren();
  $("security-event-list").replaceChildren();
  $("security-error").textContent = "";
  try {
    const [sessions, events] = await Promise.all([
      api("/v1/me/sessions"),
      api("/v1/me/security-events"),
    ]);
    if (authGeneration !== state.authGeneration) return;
    if (!sessions.length) $("session-list").textContent = "No sessions found.";
    sessions.forEach((session) => {
      const row = createNode("div", "security-row");
      const info = createNode("div", "security-info");
      info.append(createNode(
        "strong", "", session.is_current ? "This session" : "Signed-in session",
      ));
      const status = session.revoked_at ? "Revoked" :
        new Date(session.expires_at).getTime() <= Date.now() ? "Expired" : "Active";
      info.append(createNode(
        "small", "", `${status} · Started ${dateLabel(session.created_at)} · Expires ${dateLabel(session.expires_at)}`,
      ));
      row.append(info);
      if (session.is_current) {
        row.append(createNode("span", "pill", "Current"));
      } else if (!session.revoked_at && status === "Active") {
        const revoke = createNode("button", "secondary", "Revoke");
        revoke.type = "button";
        revoke.addEventListener("click", async () => {
          if (!window.confirm("Revoke this session? Its access and refresh tokens will stop working.")) return;
          try {
            await api(`/v1/me/sessions/${session.id}`, { method: "DELETE" });
            await loadSecurity();
            toast("Session revoked");
          } catch (error) { toast(error.message); }
        });
        row.append(revoke);
      }
      $("session-list").append(row);
    });
    if (!events.length) $("security-event-list").textContent = "No security activity recorded yet.";
    events.slice(0, 20).forEach((event) => {
      const row = createNode("div", "security-row security-event");
      const info = createNode("div", "security-info");
      info.append(createNode(
        "strong", "", event.event_type.replaceAll(".", " ").replaceAll("_", " "),
      ));
      const details = Object.keys(event.details || {}).length
        ? ` · ${JSON.stringify(event.details)}` : "";
      info.append(createNode(
        "small", "", `${dateLabel(event.created_at)}${details}`,
      ));
      row.append(info);
      $("security-event-list").append(row);
    });
  } catch (error) {
    if (authGeneration === state.authGeneration) {
      $("session-list").textContent = "Security information is unavailable.";
      $("security-event-list").textContent = "Security information is unavailable.";
      $("security-error").textContent = error.message;
    }
  }
}

async function refreshAll() {
  if (!state.workspaceId) {
    await loadWorkspaces();
    return;
  }
  await loadProjects();
  await Promise.all([loadCalibration(), loadAudit(), loadTeam()]);
  toast("Workspace data refreshed");
}

$("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("auth-error");
  const email = $("auth-email").value.trim();
  const password = $("auth-password").value;
  try {
    if (state.registerMode) {
      const registration = await api("/v1/auth/register", {
        method: "POST", body: { email, password },
      });
      if (!registration.email_verified) {
        setAuthMode(false);
        $("auth-info").textContent =
          "Account created. Check your inbox for the verification link before signing in.";
        return;
      }
    }
    await api("/v1/auth/cookie/login", {
      method: "POST", body: {
        email, password, totp_code: $("auth-mfa-code").value.trim() || null,
      },
    });
    state.authGeneration += 1;
    state.refreshPromise = null;
    state.token = null;
    state.refreshToken = null;
    $("auth-mfa-code").value = "";
    sessionStorage.removeItem("timez_token");
    sessionStorage.removeItem("timez_refresh_token");
    await boot();
  } catch (error) {
    setError("auth-error", error.message);
  }
});

$("auth-switch").addEventListener("click", () => setAuthMode(!state.registerMode));
$("auth-forgot").addEventListener("click", async () => {
  setError("auth-error");
  const email = $("auth-email").value.trim();
  if (!email) {
    setError("auth-error", "Enter your email address first.");
    return;
  }
  try {
    await api("/v1/auth/forgot-password", { method: "POST", body: { email } });
    $("auth-info").textContent =
      "If that account exists, password reset instructions will be sent to its email address.";
  } catch {
    $("auth-info").textContent =
      "If that account exists, password reset instructions will be sent to its email address.";
  }
});
$("auth-resend").addEventListener("click", async () => {
  setError("auth-error");
  const email = $("auth-email").value.trim();
  if (!email) {
    setError("auth-error", "Enter your email address first.");
    return;
  }
  try {
    await api("/v1/auth/resend-verification", { method: "POST", body: { email } });
  } catch {}
  $("auth-info").textContent =
    "If that account needs verification, a new link will be sent to its email address.";
});
$("reset-password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("auth-error");
  try {
    await api("/v1/auth/reset-password", {
      method: "POST",
      body: { token: state.resetToken, password: $("reset-password").value },
    });
    $("reset-password").value = "";
    await signOut(false, false);
    setAuthMode(false);
    $("auth-info").textContent = "Password updated. Sign in with your new password.";
  } catch (error) {
    setError("auth-error", error.message);
  }
});
async function handleAuthLink() {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const verifyToken = params.get("verify_email");
  const resetToken = params.get("reset_password");
  const inviteToken = params.get("accept_invite");
  if (!verifyToken && !resetToken && !inviteToken) return;
  window.history.replaceState({}, "", window.location.pathname + window.location.search);
  if (inviteToken) {
    state.pendingInviteToken = inviteToken;
    localStorage.setItem("timez_pending_invite", inviteToken);
    if (!state.token && !readCookie("timez_csrf")) {
      showAuth();
      $("auth-info").textContent = "You have a workspace invitation. Sign in or create an account using the invited email address.";
    }
    return;
  }
  showAuth();
  if (verifyToken) {
    try {
      await api("/v1/auth/verify-email", {
        method: "POST", body: { token: verifyToken },
      });
      $("auth-info").textContent = "Email verified. You can now sign in.";
    } catch (error) {
      setError("auth-error", error.message);
    }
    return;
  }
  state.resetToken = resetToken;
  $("auth-form").classList.add("hidden");
  $("auth-switch-row").classList.add("hidden");
  $("auth-links").classList.add("hidden");
  $("reset-password-form").classList.remove("hidden");
  $("auth-info").textContent = "Choose a new password. This reset link can only be used once.";
}

$("logout").addEventListener("click", () => signOut());
$("workspace-select").addEventListener("change", async () => {
  try { await loadWorkspace(); } catch (error) { toast(error.message); }
});
$("new-workspace").addEventListener("click", async () => {
  const name = window.prompt("Workspace name:");
  if (!name?.trim()) return;
  try {
    const workspace = await api("/v1/workspaces", { method: "POST", body: { name } });
    state.workspaces.push(workspace);
    option($("workspace-select"), workspace.id, workspace.name);
    $("workspace-select").value = workspace.id;
    await loadWorkspace();
    toast("Workspace created");
  } catch (error) { toast(error.message); }
});
$("project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("project-name").value.trim();
  if (!name || !state.workspaceId) return;
  try {
    const project = await api(`/v1/workspaces/${state.workspaceId}/projects`, {
      method: "POST", body: { name },
    });
    $("project-name").value = "";
    await loadProjects();
    $("forecast-project").value = project.id;
    await selectProject(project.id);
    await loadAudit();
    toast("Project created");
  } catch (error) { toast(error.message); }
});
$("forecast-project").addEventListener("change", (event) => selectProject(event.target.value));
$("add-task").addEventListener("click", () => {
  const name = $("task-name").value.trim();
  const optimistic = Number($("task-o").value);
  const likely = Number($("task-m").value);
  const pessimistic = Number($("task-p").value);
  if (!name) return toast("Enter a task name");
  if (![optimistic, likely, pessimistic].every(Number.isFinite) ||
      optimistic < 0 || optimistic > likely || likely > pessimistic) {
    return toast("Use 0 ≤ optimistic ≤ likely ≤ pessimistic");
  }
  if (state.draftTasks.some((task) => task.name === name)) return toast("Task names must be unique");
  state.draftTasks.push({ name, optimistic_hours: optimistic, likely_hours: likely, pessimistic_hours: pessimistic });
  $("task-name").value = "";
  renderDraftTasks();
});
function renderDraftTasks() {
  const list = $("task-draft");
  list.replaceChildren();
  if (!state.draftTasks.length) list.append(createNode("span", "muted", "No tasks added yet."));
  state.draftTasks.forEach((task, index) => {
    const row = createNode("div", "draft-row");
    row.append(createNode("strong", "", task.name));
    row.append(createNode("span", "", `${task.optimistic_hours}/${task.likely_hours}/${task.pessimistic_hours}h`));
    const remove = createNode("button", "", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${task.name}`);
    remove.addEventListener("click", () => {
      state.draftTasks.splice(index, 1);
      renderDraftTasks();
    });
    row.append(remove);
    list.append(row);
  });
  $("task-total").textContent = `${state.draftTasks.length} task(s)`;
  $("save-forecast").disabled = !["owner", "admin"].includes(state.workspaceRole) || !state.draftTasks.length || !state.projectId;
}
$("save-forecast").addEventListener("click", async () => {
  setError("forecast-error");
  if (!state.projectId || !state.draftTasks.length) return;
  try {
    await api(`/v1/workspaces/${state.workspaceId}/projects/${state.projectId}/forecasts`, {
      method: "POST", body: { tasks: state.draftTasks },
    });
    state.draftTasks = [];
    renderDraftTasks();
    await loadForecasts();
    await loadCalibration();
    await loadAudit();
    toast("Forecast generated and saved");
  } catch (error) { setError("forecast-error", error.message); }
});
$("actual-forecast").addEventListener("change", (event) => selectForecast(event.target.value));
$("save-actual").addEventListener("click", async () => {
  setError("actual-error");
  const forecast = state.forecasts.find((item) => item.id === $("actual-forecast").value);
  const task = $("actual-task").value;
  const hours = Number($("actual-hours").value);
  if (!forecast || !task || !Number.isFinite(hours) || hours < 0) {
    return setError("actual-error", "Choose a forecast and task, then enter valid actual hours.");
  }
  try {
    await api(
      `/v1/workspaces/${state.workspaceId}/projects/${state.projectId}/forecasts/${forecast.id}/actuals`,
      { method: "POST", body: {
        task_name: task, actual_hours: hours,
        evidence_ref: $("actual-evidence").value.trim() || null,
        notes: $("actual-notes").value.trim() || null,
      }},
    );
    $("actual-hours").value = "";
    $("actual-evidence").value = "";
    $("actual-notes").value = "";
    await Promise.all([loadActuals(), updateActualCount(), loadCalibration(), loadAudit()]);
    toast("Actual effort recorded");
  } catch (error) { setError("actual-error", error.message); }
});
$("invite-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const workspaceId = state.workspaceId;
  const authGeneration = state.authGeneration;
  try {
    const invite = await api(`/v1/workspaces/${workspaceId}/invites`, {
      method: "POST", body: { email: $("invite-email").value.trim(), role: $("invite-role").value },
    });
    if (authGeneration !== state.authGeneration) return;
    $("invite-email").value = "";
    state.inviteTokens[workspaceId] = invite;
    if (state.workspaceId === workspaceId) {
      renderInviteToken();
      await loadTeam();
      if (authGeneration !== state.authGeneration) return;
      renderInviteToken();
      await loadAudit();
      toast(invite.delivery_status === "sent" ? "Invitation email sent" : "Invite created; share the token manually");
    }
  } catch (error) {
    if (authGeneration === state.authGeneration && state.workspaceId === workspaceId) {
      setError("team-error", error.message);
    }
  }
});
$("accept-invite-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const authGeneration = state.authGeneration;
  try {
    const submittedToken = $("accept-invite-token").value.trim();
    const accepted = await api("/v1/invites/accept", {
      method: "POST", body: { token: submittedToken },
    });
    if (authGeneration !== state.authGeneration) return;
    if (state.pendingInviteToken === submittedToken) {
      state.pendingInviteToken = null;
      localStorage.removeItem("timez_pending_invite");
    }
    $("accept-invite-token").value = "";
    toast("Invitation accepted. Loading your workspace…");
    try {
      state.workspaces = await api("/v1/workspaces");
      if (authGeneration !== state.authGeneration) return;
      clearSelect($("workspace-select"), "Choose workspace");
      state.workspaces.forEach((workspace) => option($("workspace-select"), workspace.id, workspace.name));
      const joined = state.workspaces.find((workspace) => workspace.id === accepted.workspace_id);
      if (!joined) {
        toast("You joined the workspace, but it is not available in the refreshed list. Refresh to retry.");
        return;
      }
      state.workspaceId = joined.id;
      $("workspace-select").value = joined.id;
      await loadWorkspace();
    } catch {
      if (authGeneration === state.authGeneration) {
        toast("You joined the workspace. Workspace loading failed; use Refresh to retry.");
      }
    }
  } catch (error) {
    if (authGeneration === state.authGeneration) setError("team-error", error.message);
  }
});
function showMfaRecoveryCodes(codes) {
  state.mfaRecoveryCodes = codes;
  const container = $("mfa-recovery-list");
  container.replaceChildren();
  codes.forEach((code) => container.append(createNode("code", "mfa-recovery-code", code)));
  $("mfa-recovery-codes").classList.remove("hidden");
}

$("mfa-enroll-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("mfa-error");
  try {
    const result = await api("/v1/me/mfa/enroll", {
      method: "POST", body: { password: $("mfa-enroll-password").value },
    });
    $("mfa-enroll-password").value = "";
    $("mfa-secret").textContent = result.secret;
    $("mfa-otpauth-link").href = result.otpauth_uri;
    $("mfa-enrollment").classList.remove("hidden");
    $("mfa-confirm-code").focus();
    toast("Authenticator setup started; confirm with a current code.");
  } catch (error) { setError("mfa-error", error.message); }
});

$("mfa-confirm-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("mfa-error");
  try {
    const result = await api("/v1/me/mfa/enable", {
      method: "POST", body: {
        password: $("mfa-confirm-password").value,
        code: $("mfa-confirm-code").value.trim(),
      },
    });
    $("mfa-confirm-password").value = "";
    $("mfa-confirm-code").value = "";
    state.user.mfa_enabled = true;
    await loadSecurity();
    showMfaRecoveryCodes(result.recovery_codes);
    toast("MFA enabled. Save your recovery codes now.");
  } catch (error) { setError("mfa-error", error.message); }
});

$("mfa-recovery-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("mfa-error");
  try {
    const result = await api("/v1/me/mfa/recovery-codes", {
      method: "POST", body: {
        password: $("mfa-recovery-password").value,
        code: $("mfa-recovery-proof").value.trim(),
      },
    });
    $("mfa-recovery-password").value = "";
    $("mfa-recovery-proof").value = "";
    showMfaRecoveryCodes(result.recovery_codes);
    toast("Recovery codes regenerated. Previous codes are invalid.");
  } catch (error) { setError("mfa-error", error.message); }
});

$("mfa-disable-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("mfa-error");
  if (!window.confirm("Disable multi-factor authentication for this account?")) return;
  try {
    await api("/v1/me/mfa/disable", {
      method: "POST", body: {
        password: $("mfa-disable-password").value,
        code: $("mfa-disable-proof").value.trim(),
      },
    });
    $("mfa-disable-password").value = "";
    $("mfa-disable-proof").value = "";
    state.user.mfa_enabled = false;
    await loadSecurity();
    toast("MFA disabled");
  } catch (error) { setError("mfa-error", error.message); }
});

$("mfa-copy-recovery").addEventListener("click", async () => {
  if (!state.mfaRecoveryCodes.length) return;
  try {
    await navigator.clipboard.writeText(state.mfaRecoveryCodes.join("\n"));
    toast("Recovery codes copied");
  } catch { toast("Copy is unavailable; select the codes and copy them manually."); }
});

$("refresh").addEventListener("click", () => refreshAll().catch((error) => toast(error.message)));
$("refresh-audit").addEventListener("click", () => loadAudit().catch((error) => toast(error.message)));
$("refresh-security").addEventListener("click", () => loadSecurity().catch((error) => toast(error.message)));
$("logout-all").addEventListener("click", async () => {
  if (!window.confirm("Sign out every active TimeZ session, including this device?")) return;
  try {
    await api("/v1/auth/logout-all", { method: "POST" });
    await signOut(false, false);
    toast("All sessions revoked. You have been signed out.");
  } catch (error) { toast(error.message); }
});
document.querySelectorAll(".nav-item").forEach((link) => {
  link.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach((item) => item.classList.remove("active"));
    link.classList.add("active");
  });
});

async function boot() {
  const generation = state.authGeneration;
  try {
    const me = await api("/v1/me");
    state.user = me;
    $("user-email").textContent = me.email;
    $("user-avatar").textContent = me.email.slice(0, 1).toUpperCase();
    showApp();
    await loadWorkspaces();
    if (generation !== state.authGeneration) return;
    await loadSecurity();
    await acceptPendingInvite();
  } catch (error) {
    if (generation !== state.authGeneration) return;
    if (!state.token || error.status === 401) {
      if (state.token) signOut(false, false);
      showAuth();
      if (error.message) setError("auth-error", error.message);
    } else {
      showApp();
      toast("Signed in, but workspace data could not load. Use Refresh to retry.");
    }
  }
}

setAuthMode(false);
const initialAuthParams = new URLSearchParams(window.location.hash.replace(/^#/, ""));
const hasAuthLink = initialAuthParams.has("verify_email") || initialAuthParams.has("reset_password");
handleAuthLink();
renderDraftTasks();
if ((state.token || readCookie("timez_csrf")) && !hasAuthLink) boot();
else {
  showAuth();
  if (state.pendingInviteToken && !hasAuthLink) {
    $("auth-info").textContent = "You have a pending workspace invitation. Sign in or create an account using the invited email address.";
  }
}
