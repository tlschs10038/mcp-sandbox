/* MCP Sandbox — schema-driven console for two remote MCP servers.
 * No cookies, no analytics, no localStorage/sessionStorage. Everything lives in memory.
 */
(function () {
  "use strict";

  var PROTOCOL_VERSION = "2025-06-18";
  var FETCH_TIMEOUT_MS = 15000;
  var CLIENT_LIST = [
    {
      id: "claude-code",
      name: "Claude Code",
      file: ".mcp.json",
      note: function (key, url) {
        return "Project-scoped .mcp.json in the folder you open with Claude Code. CLI equivalent: claude mcp add --transport http " + key + " " + url + " (add --scope user to register it globally).";
      },
      config: function (key, url) {
        var servers = {};
        servers[key] = { type: "http", url: url };
        return { mcpServers: servers };
      }
    },
    {
      id: "cursor",
      name: "Cursor",
      file: ".cursor/mcp.json",
      note: function (key, url) {
        return "Project-level .cursor/mcp.json (or the same mcpServers block in Cursor Settings → MCP). Cursor connects to the url over Streamable HTTP; the server key is " + key + ".";
      },
      config: function (key, url) {
        var servers = {};
        servers[key] = { url: url };
        return { mcpServers: servers };
      }
    },
    {
      id: "vscode",
      name: "VS Code",
      file: ".vscode/mcp.json",
      note: function (key, url) {
        return "VS Code uses a top-level \"servers\" key. Open the Command Palette and run \"MCP: List Servers\" to start " + key + " (" + url + ").";
      },
      config: function (key, url) {
        var servers = {};
        servers[key] = { type: "http", url: url };
        return { servers: servers };
      }
    },
    {
      id: "claude-desktop",
      name: "Claude Desktop",
      file: "claude_desktop_config.json",
      note: function (key, url) {
        return "Claude Desktop can add a remote server directly under Settings → Connectors; builds without that flow use the local mcp-remote bridge shown here for " + url + ".";
      },
      config: function (key, url) {
        var servers = {};
        servers[key] = { command: "npx", args: ["-y", "mcp-remote", url] };
        return { mcpServers: servers };
      }
    }
  ];
  var SERVER_NOTES = {
    "korea-tools": "Korean contest & grant deadlines, taxes, payroll, housing and loan calculators. Calls return a receipt {id, as_of} and a source_page.",
    "global-format-tools": "Format and checksum checks for IBAN, phone, postal code, email and identifiers, plus country facts and business days."
  };

  var state = {
    snapshot: null,
    serverId: null,
    toolName: null,
    filter: "",
    editorMode: "form",
    respTab: "pretty",
    clientId: "claude-code",
    lastRequest: null,
    lastResult: null,
    liveStatus: {},
    activePreset: -1,
    lastToolByServer: {},
    rpcId: 1
  };

  var $ = function (id) { return document.getElementById(id); };

  /* ---------- small helpers ---------- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function highlightJson(value) {
    var text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    var escaped = esc(text);
    return escaped.replace(
      /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g,
      function (m) {
        var cls = "num";
        if (/^"/.test(m)) cls = /:$/.test(m) ? "key" : "str";
        else if (/^(true|false)$/.test(m)) cls = "bool";
        else if (m === "null") cls = "null";
        return '<span class="j-' + cls + '">' + m + "</span>";
      }
    );
  }
  function formatBytes(n) {
    if (n < 1024) return n + " B";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " kB";
    return (n / 1024 / 1024).toFixed(2) + " MB";
  }
  function nowKstLabel() {
    try {
      return new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hour12: false
      }).format(new Date()).replace(",", "") + " (browser clock)";
    } catch (e) { return new Date().toISOString(); }
  }
  var toastTimer = null;
  function toast(msg) {
    var el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("show"); }, 2200);
  }
  function copyText(text, label) {
    function done() { toast("Copied " + label); }
    function fallback() {
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "0";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.select();
        var ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) done(); else toast("Copy blocked by the browser — select the text and copy it manually");
      } catch (e) { toast("Copy failed — select the text and copy it manually"); }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fallback);
    } else fallback();
  }
  function shellSingleQuote(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'"; }
  function safeFilePart(s) { return String(s).replace(/[^a-zA-Z0-9_-]/g, "_"); }

  /* ---------- snapshot accessors ---------- */
  function activeServer() {
    if (!state.snapshot) return null;
    for (var i = 0; i < state.snapshot.servers.length; i++) {
      if (state.snapshot.servers[i].id === state.serverId) return state.snapshot.servers[i];
    }
    return state.snapshot.servers[0] || null;
  }
  function activeTool() {
    var s = activeServer();
    if (!s) return null;
    for (var i = 0; i < s.tools.length; i++) if (s.tools[i].name === state.toolName) return s.tools[i];
    return null;
  }
  function toolsTotal() {
    if (!state.snapshot) return 0;
    return state.snapshot.servers.reduce(function (a, s) { return a + s.tools.length; }, 0);
  }

  /* ---------- server explorer ---------- */
  function renderServerTabs() {
    var wrap = $("server-tabs");
    wrap.innerHTML = "";
    state.snapshot.servers.forEach(function (server) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "seg-btn";
      btn.setAttribute("aria-pressed", String(server.id === state.serverId));
      btn.dataset.server = server.id;
      var t = document.createElement("span");
      t.textContent = server.title;
      var c = document.createElement("span");
      c.className = "srv-count";
      c.textContent = server.tools.length + " tools";
      btn.appendChild(t);
      btn.appendChild(c);
      btn.addEventListener("click", function () { switchServer(server.id); });
      wrap.appendChild(btn);
    });
  }

  function renderServerCard() {
    var server = activeServer();
    if (!server) return;
    $("server-name").textContent = server.title;
    $("server-version").textContent = "v" + (server.version || "?");
    $("server-endpoint").textContent = server.endpoint;
    $("server-protocol").textContent = "Protocol " + (server.protocol_version || "?") + " · Streamable HTTP · stateless POST";
    $("server-snapshot-line").textContent = "Schema snapshot: " + state.snapshot.generated_at_label;
    var regLine = $("server-registry-line");
    if (regLine) {
      var reg = server.registry || {};
      if (reg.latest_version) {
        regLine.textContent = String(reg.latest_version) === String(server.version)
          ? "MCP Registry latest: v" + reg.latest_version + " · matches live"
          : "MCP Registry latest: v" + reg.latest_version + " · live endpoint: v" + server.version;
      } else {
        regLine.textContent = "";
      }
    }

    var live = state.liveStatus[server.id];
    var cors = server.cors || {};
    var corsLine = $("server-cors-line");
    if (live && live.state === "live") {
      corsLine.dataset.state = "open";
      corsLine.textContent = "Browser calls: live · answered in " + live.ms + " ms";
    } else if (live && live.state === "blocked") {
      corsLine.dataset.state = "blocked";
      corsLine.textContent = "Browser calls: blocked · " + live.reason;
    } else if (cors.browser_callable) {
      corsLine.dataset.state = "open";
      corsLine.textContent = "Browser calls: allowed at snapshot time · Access-Control-Allow-Origin present";
    } else {
      corsLine.dataset.state = "blocked";
      corsLine.textContent = "Browser calls: blocked · OPTIONS " + (cors.options_status != null ? cors.options_status : "?") + ", no Access-Control-Allow-Origin (measured " + state.snapshot.generated_at_label + ")";
    }

    var probeBtn = $("probe-live");
    probeBtn.disabled = !!(live && live.state === "checking");
    probeBtn.textContent = live && live.state === "checking" ? "Probing…" : "Probe live connection";

    var probeOut = $("probe-result");
    if (!live || live.state === "unknown") {
      probeOut.textContent = "";
      probeOut.removeAttribute("data-state");
    } else if (live.state === "checking") {
      probeOut.dataset.state = "working";
      probeOut.textContent = "Sending JSON-RPC initialize from this browser…";
    } else if (live.state === "live") {
      probeOut.dataset.state = "live";
      probeOut.textContent = "Live: initialize returned " + live.serverName + " v" + live.version + " in " + live.ms + " ms.";
    } else if (live.state === "blocked") {
      probeOut.dataset.state = "blocked";
      probeOut.textContent = "Blocked: " + live.reason;
    }
    updateModePill();
  }

  function updateModePill() {
    var pill = $("mode-pill");
    var text = $("mode-pill-text");
    var live = state.liveStatus[state.serverId];
    var server = activeServer();
    var corsReady = !!(server && server.cors && server.cors.browser_callable);
    if (live && live.state === "live") {
      pill.dataset.mode = "live";
      text.textContent = "Live · browser calls allowed";
      pill.title = "A real JSON-RPC response was received from this server in this browser.";
    } else if ((!live || live.state !== "blocked") && corsReady) {
      pill.dataset.mode = "ready";
      text.textContent = "Live-ready · press Run";
      pill.title = "The schema snapshot measured Access-Control-Allow-Origin as allowed. Press Run or Probe to send a real call from this browser.";
    } else {
      pill.dataset.mode = "snapshot";
      text.textContent = "Snapshot mode";
      pill.title = live && live.state === "blocked"
        ? "Browser calls to this server are blocked by CORS; schemas come from the saved live snapshot."
        : "Schemas come from tools-snapshot.json; live browser calls are attempted only when you press Run or Probe.";
    }
    $("connect-server-name").textContent = activeServer() ? activeServer().title : "";
  }

  function renderToolList() {
    var server = activeServer();
    var list = $("tool-list");
    list.innerHTML = "";
    if (!server) return;
    var q = state.filter.trim().toLowerCase();
    var shown = 0;
    server.tools.forEach(function (tool) {
      var hay = (tool.name + " " + (tool.title || "") + " " + (tool.description || "")).toLowerCase();
      if (q && hay.indexOf(q) === -1) return;
      shown++;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tool-item";
      btn.setAttribute("aria-current", String(tool.name === state.toolName));
      btn.dataset.tool = tool.name;
      var title = document.createElement("span");
      title.className = "ti-title";
      title.textContent = tool.title || tool.name;
      var name = document.createElement("span");
      name.className = "ti-name";
      name.textContent = tool.name;
      btn.appendChild(title);
      btn.appendChild(name);
      btn.addEventListener("click", function () { selectTool(tool.name, { scroll: true }); });
      list.appendChild(btn);
    });
    if (!shown) {
      var p = document.createElement("p");
      p.className = "empty-list";
      p.textContent = q ? "No tool matches “" + state.filter.trim() + "”." : "This server lists no tools.";
      list.appendChild(p);
    }
    $("tool-count").textContent = shown + " of " + server.tools.length + " tools";
  }

  function updateToolSelection() {
    Array.prototype.forEach.call($("tool-list").querySelectorAll(".tool-item"), function (btn) {
      btn.setAttribute("aria-current", String(btn.dataset.tool === state.toolName));
    });
  }

  function switchServer(id) {
    if (state.serverId === id) return;
    state.serverId = id;
    state.filter = "";
    $("tool-search").value = "";
    renderServerTabs();
    var server = activeServer();
    var preferred = state.lastToolByServer[id];
    var pick = server.tools[0] ? server.tools[0].name : null;
    if (preferred) {
      for (var i = 0; i < server.tools.length; i++) if (server.tools[i].name === preferred) pick = preferred;
    }
    state.toolName = pick;
    renderServerCard();
    renderToolList();
    if (pick) selectTool(pick, { updateHash: true }); else resetWorkspace();
    renderConnect();
  }

  /* ---------- workspace ---------- */
  function selectTool(name, opts) {
    opts = opts || {};
    var server = activeServer();
    var tool = null;
    var owningServer = null;
    state.snapshot.servers.forEach(function (s) {
      s.tools.forEach(function (t) { if (t.name === name && !tool) { tool = t; owningServer = s; } });
    });
    if (!tool) return;
    if (owningServer.id !== state.serverId) {
      state.serverId = owningServer.id;
      renderServerTabs();
      renderServerCard();
      renderConnect();
    }
    server = owningServer;
    state.toolName = tool.name;
    state.lastToolByServer[server.id] = tool.name;
    state.editorMode = "form";
    state.respTab = "pretty";
    state.activePreset = -1;
    state.lastRequest = null;
    state.lastResult = null;
    clearFormError();

    $("crumb-server").textContent = server.title;
    $("crumb-tool").textContent = tool.name;
    $("tool-title").textContent = tool.title || tool.name;
    $("tool-desc").textContent = tool.description || "No description supplied by the server.";
    document.title = (tool.title || tool.name) + " · " + server.title + " — MCP Sandbox";

    renderBadges(tool);
    renderPresets(tool);
    renderForm(tool);
    $("schema-view").innerHTML = highlightJson(tool.inputSchema || {});
    $("output-schema-view").innerHTML = highlightJson(tool.outputSchema || {});
    setEditorMode("form");
    setRespTab("pretty");
    renderInitialResponse();
    updateToolSelection();
    if (opts.updateHash) {
      try { history.replaceState(null, "", "#tool=" + encodeURIComponent(tool.name)); } catch (e) {}
    }
    if (opts.scroll && window.matchMedia("(max-width: 980px)").matches) {
      var wc = $("workspace-content");
      if (wc && wc.scrollIntoView) wc.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function resetWorkspace() {
    $("workspace-empty").hidden = false;
    $("workspace-content").hidden = true;
  }

  function renderBadges(tool) {
    var wrap = $("tool-badges");
    wrap.innerHTML = "";
    var a = tool.annotations || {};
    function add(text, tone) {
      var s = document.createElement("span");
      s.className = "badge";
      if (tone) s.dataset.tone = tone;
      s.textContent = text;
      wrap.appendChild(s);
    }
    if (a.readOnlyHint === true) add("read-only", "ok");
    if (a.destructiveHint === true) add("destructive", "warn");
    if (a.idempotentHint === true) add("idempotent");
    if (a.openWorldHint === true) add("open-world", "accent");
    else if (a.openWorldHint === false) add("closed-world");
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    var keys = Object.keys(props);
    var req = (tool.inputSchema && tool.inputSchema.required) || [];
    add(keys.length + (keys.length === 1 ? " field" : " fields"));
    if (req.length) add(req.length + " required");
    if (tool.outputSchema && tool.outputSchema.properties) {
      var outCount = Object.keys(tool.outputSchema.properties).length;
      add(outCount + " output" + (outCount === 1 ? " field" : " fields"), "accent");
    }
  }

  function defaultFor(prop, key) {
    if (prop && Object.prototype.hasOwnProperty.call(prop, "default")) return prop["default"];
    if (prop && prop.type === "boolean") return false;
    return undefined;
  }

  function renderPresets(tool) {
    var server = activeServer();
    var samples = (server.samples && server.samples[tool.name]) || [];
    var wrap = $("preset-chips");
    wrap.innerHTML = "";
    $("preset-row").hidden = samples.length === 0;
    samples.forEach(function (sample, idx) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "preset-chip";
      btn.setAttribute("aria-pressed", "false");
      btn.textContent = sample.label;
      btn.addEventListener("click", function () {
        state.activePreset = idx;
        Array.prototype.forEach.call(wrap.children, function (c, i) {
          c.setAttribute("aria-pressed", String(i === idx));
        });
        applyArgs(sample.arguments || {}, tool);
      });
      wrap.appendChild(btn);
    });
  }

  function fieldId(key) { return "f-" + safeFilePart(key); }

  function renderForm(tool) {
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    var required = (tool.inputSchema && tool.inputSchema.required) || [];
    var wrap = $("form-fields");
    wrap.innerHTML = "";
    var keys = Object.keys(props);
    if (!keys.length) {
      var p = document.createElement("p");
      p.className = "hint";
      p.textContent = "This tool takes no arguments. Run it as is.";
      wrap.appendChild(p);
      return;
    }
    keys.forEach(function (key) {
      var prop = props[key] || {};
      var isReq = required.indexOf(key) !== -1;
      var type = prop.type || (prop.enum ? "string" : "string");
      var field = document.createElement("div");
      field.className = "field" + (type === "boolean" ? " field-check" : "");
      field.dataset.key = key;

      var head = document.createElement("div");
      head.className = "field-head";
      var label = document.createElement("label");
      label.htmlFor = fieldId(key);
      label.textContent = key;
      if (isReq) {
        var req = document.createElement("span");
        req.className = "req";
        req.textContent = "*";
        req.setAttribute("aria-label", "required");
        label.appendChild(req);
      }
      var tag = document.createElement("span");
      tag.className = "type-tag";
      tag.textContent = Array.isArray(type) ? type.join(" | ") : type + (prop.enum ? " · enum" : "");
      head.appendChild(label);
      head.appendChild(tag);
      field.appendChild(head);

      var control;
      if (prop.enum && Array.isArray(prop.enum) && type !== "boolean") {
        control = document.createElement("select");
        var blank = document.createElement("option");
        blank.value = "";
        blank.textContent = isReq ? "— select a value —" : "— not set (server default) —";
        control.appendChild(blank);
        prop.enum.forEach(function (v) {
          var o = document.createElement("option");
          o.value = String(v);
          o.textContent = String(v);
          control.appendChild(o);
        });
        if (isReq) control.required = true;
      } else if (type === "boolean") {
        control = document.createElement("input");
        control.type = "checkbox";
        control.className = "switch";
        control.checked = defaultFor(prop, key) === true;
      } else if (type === "integer" || type === "number") {
        control = document.createElement("input");
        control.type = "number";
        control.step = type === "integer" ? "1" : "any";
        control.inputMode = type === "integer" ? "numeric" : "decimal";
        if (prop.minimum != null) control.min = String(prop.minimum);
        if (prop.maximum != null) control.max = String(prop.maximum);
        if (prop.exclusiveMinimum != null) control.min = String(Number(prop.exclusiveMinimum) + (type === "integer" ? 1 : 0.000001));
        if (prop.exclusiveMaximum != null) control.max = String(Number(prop.exclusiveMaximum) - (type === "integer" ? 1 : 0.000001));
        if (prop["default"] != null && typeof prop["default"] !== "object") control.placeholder = String(prop["default"]);
        if (isReq) control.required = true;
      } else if (type === "array") {
        control = document.createElement("input");
        control.type = "text";
        control.placeholder = '["AI", "장학금"] — comma-separated or JSON array';
        control.autocomplete = "off";
        control.spellcheck = false;
      } else if (type === "object") {
        control = document.createElement("textarea");
        control.rows = 3;
        control.placeholder = "{}";
        control.spellcheck = false;
      } else {
        control = document.createElement("input");
        control.type = "text";
        control.autocomplete = "off";
        control.spellcheck = false;
        if (prop.maxLength != null) control.maxLength = prop.maxLength;
        if (prop.pattern) control.pattern = prop.pattern;
        if (prop.format === "date" || /(^|_)(date|from|to)($|_)/.test(key)) control.placeholder = "YYYY-MM-DD";
        else if (prop["default"] != null && typeof prop["default"] === "string") control.placeholder = prop["default"];
        if (isReq) control.required = true;
      }
      control.id = fieldId(key);
      control.name = key;
      control.dataset.key = key;
      control.dataset.type = type;
      if (prop.type === "array") control.dataset.type = "array";

      var d = defaultFor(prop, key);
      if (d !== undefined && type !== "boolean") {
        if (type === "array" || type === "object") control.value = JSON.stringify(d);
        else control.value = String(d);
      }

      if (type === "boolean") {
        var row = document.createElement("label");
        row.className = "check-row";
        row.htmlFor = fieldId(key);
        var text = document.createElement("span");
        text.className = "switch-text";
        text.textContent = prop.description || key;
        row.appendChild(control);
        row.appendChild(text);
        field.appendChild(row);
      } else {
        field.appendChild(control);
      }

      var hintParts = [];
      if (prop.description) hintParts.push(prop.description);
      if (d !== undefined) hintParts.push("default: " + (typeof d === "string" ? JSON.stringify(d) : String(d)));
      if (prop.minimum != null || prop.maximum != null) {
        hintParts.push("range: " + (prop.minimum != null ? prop.minimum : "…") + " – " + (prop.maximum != null ? prop.maximum : "…"));
      }
      if (prop.maxLength != null) hintParts.push("max length " + prop.maxLength);
      if (type === "array") hintParts.push("comma-separated values or a JSON array");
      if (prop.pattern) hintParts.push("pattern: " + prop.pattern);
      if (hintParts.length) {
        var hint = document.createElement("p");
        hint.className = "field-hint";
        hint.textContent = hintParts.join(" · ");
        field.appendChild(hint);
      }

      if (type !== "boolean") {
        control.addEventListener("input", function () { markEdited(); });
        control.addEventListener("change", function () { markEdited(); });
      } else {
        control.addEventListener("change", function () { markEdited(); });
      }
      wrap.appendChild(field);
    });
  }

  function markEdited() {
    if (state.activePreset !== -1) {
      state.activePreset = -1;
      Array.prototype.forEach.call($("preset-chips").children, function (c) {
        c.setAttribute("aria-pressed", "false");
      });
    }
    clearFormError();
  }

  function controlsOfForm() {
    return Array.prototype.slice.call($("form-fields").querySelectorAll("input[id], select[id], textarea[id]"));
  }

  function readArgsFromForm() {
    var tool = activeTool();
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    var required = (tool.inputSchema && tool.inputSchema.required) || [];
    var args = {};
    var errors = [];
    var firstBad = null;
    clearFormError();
    controlsOfForm().forEach(function (el) {
      var key = el.dataset.key;
      var prop = props[key] || {};
      var type = el.dataset.type;
      el.removeAttribute("aria-invalid");
      if (type === "boolean") {
        args[key] = !!el.checked;
        return;
      }
      var raw = el.value;
      if (raw === "" || raw == null) {
        return;
      }
      if (type === "integer" || type === "number") {
        var num = Number(raw);
        if (raw.trim() === "" || !isFinite(num)) {
          errors.push(key + " must be a number.");
          if (!firstBad) firstBad = el;
          el.setAttribute("aria-invalid", "true");
          return;
        }
        if (type === "integer" && Math.floor(num) !== num) {
          errors.push(key + " must be an integer.");
          if (!firstBad) firstBad = el;
          el.setAttribute("aria-invalid", "true");
          return;
        }
        if (el.validity && !el.validity.valid) {
          errors.push(key + ": " + el.validationMessage);
          if (!firstBad) firstBad = el;
          el.setAttribute("aria-invalid", "true");
          return;
        }
        args[key] = num;
        return;
      }
      if (type === "array") {
        var arr;
        if (raw.trim().charAt(0) === "[") {
          try { arr = JSON.parse(raw); } catch (e) { arr = null; }
          if (!Array.isArray(arr)) {
            errors.push(key + " must be a JSON array or comma-separated values.");
            if (!firstBad) firstBad = el;
            el.setAttribute("aria-invalid", "true");
            return;
          }
        } else {
          arr = raw.split(",").map(function (s) { return s.trim(); }).filter(function (s) { return s !== ""; });
        }
        args[key] = arr;
        return;
      }
      if (type === "object") {
        try {
          var obj = JSON.parse(raw);
          if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw new Error("not an object");
          args[key] = obj;
        } catch (e) {
          errors.push(key + " must be a valid JSON object.");
          if (!firstBad) firstBad = el;
          el.setAttribute("aria-invalid", "true");
        }
        return;
      }
      if (prop.enum && prop.enum.map(String).indexOf(raw) === -1) {
        errors.push(key + " must be one of: " + prop.enum.join(", ") + ".");
        if (!firstBad) firstBad = el;
        el.setAttribute("aria-invalid", "true");
        return;
      }
      if (prop.maxLength != null && raw.length > prop.maxLength) {
        errors.push(key + " is longer than " + prop.maxLength + " characters.");
        if (!firstBad) firstBad = el;
        el.setAttribute("aria-invalid", "true");
        return;
      }
      args[key] = raw;
    });
    required.forEach(function (key) {
      var el = $(fieldId(key));
      if (args[key] === undefined || args[key] === null || args[key] === "" || (Array.isArray(args[key]) && !args[key].length)) {
        errors.push(key + " is required.");
        if (el) {
          el.setAttribute("aria-invalid", "true");
          if (!firstBad) firstBad = el;
        }
      }
    });
    if (errors.length) {
      showFormError(errors.join(" "));
      if (firstBad && firstBad.focus) firstBad.focus();
      return null;
    }
    return args;
  }

  function showFormError(msg) {
    var el = $("form-error");
    el.textContent = msg;
    el.hidden = false;
  }
  function clearFormError() {
    var el = $("form-error");
    el.textContent = "";
    el.hidden = true;
    controlsOfForm().forEach(function (c) { c.removeAttribute("aria-invalid"); });
  }
  function showRawError(msg) {
    var el = $("raw-error");
    el.textContent = msg;
    el.hidden = !msg;
  }

  function applyArgs(args, tool) {
    if (state.editorMode === "raw") {
      $("raw-input").value = JSON.stringify(args, null, 2);
      showRawError("");
      return;
    }
    setFormValues(args, tool);
  }

  function setFormValues(args, tool) {
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    controlsOfForm().forEach(function (el) {
      var key = el.dataset.key;
      var prop = props[key] || {};
      var type = el.dataset.type;
      el.removeAttribute("aria-invalid");
      var has = Object.prototype.hasOwnProperty.call(args, key);
      if (type === "boolean") {
        el.checked = has ? Boolean(args[key]) : defaultFor(prop, key) === true;
      } else if (!has) {
        var d = defaultFor(prop, key);
        if (d !== undefined && type !== "array" && type !== "object") el.value = String(d);
        else el.value = "";
      } else if (type === "array" || type === "object") {
        el.value = JSON.stringify(args[key]);
      } else {
        el.value = String(args[key]);
      }
    });
    clearFormError();
  }

  function resetFormToDefaults() {
    var tool = activeTool();
    if (!tool) return;
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    var defaults = {};
    Object.keys(props).forEach(function (key) {
      var d = defaultFor(props[key], key);
      if (d !== undefined) defaults[key] = d;
    });
    state.activePreset = -1;
    Array.prototype.forEach.call($("preset-chips").children, function (c) { c.setAttribute("aria-pressed", "false"); });
    if (state.editorMode === "raw") {
      $("raw-input").value = JSON.stringify(defaults, null, 2);
      showRawError("");
    } else {
      setFormValues(defaults, tool);
    }
  }

  function setEditorMode(mode) {
    var tool = activeTool();
    if (!tool) return;
    if (mode === "raw" && state.editorMode === "form") {
      $("raw-input").value = JSON.stringify(collectArgsSilently() || {}, null, 2);
      showRawError("");
      clearFormError();
    } else if (mode === "form" && state.editorMode === "raw") {
      var parsed;
      try {
        parsed = JSON.parse($("raw-input").value || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("arguments must be a JSON object");
      } catch (e) {
        showRawError("Raw JSON is not a valid object: " + e.message);
        return;
      }
      showRawError("");
      setFormValues(parsed, tool);
    }
    state.editorMode = mode;
    $("call-form").hidden = mode !== "form";
    $("raw-wrap").hidden = mode !== "raw";
    $("mode-form").setAttribute("aria-pressed", String(mode === "form"));
    $("mode-raw").setAttribute("aria-pressed", String(mode === "raw"));
  }

  function collectArgs() {
    if (state.editorMode === "raw") {
      var parsed;
      try {
        parsed = JSON.parse($("raw-input").value || "{}");
      } catch (e) {
        showRawError("Raw JSON is invalid: " + e.message);
        return null;
      }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        showRawError("Raw JSON must be a single object for arguments.");
        return null;
      }
      showRawError("");
      return parsed;
    }
    return readArgsFromForm();
  }

  function buildRpcRequest(args) {
    var tool = activeTool();
    return {
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name: tool.name, arguments: args }
    };
  }

  function curlSnippet(server, request) {
    var body = JSON.stringify(request);
    return "curl -sS -X POST " + shellSingleQuote(server.endpoint) + " \\\n" +
      "  -H 'Content-Type: application/json' \\\n" +
      "  -H 'Accept: application/json, text/event-stream' \\\n" +
      "  -d " + shellSingleQuote(body);
  }

  function pythonSnippet(server, request) {
    return "import json, urllib.request\n\n" +
      "body = json.dumps(" + JSON.stringify(request) + ").encode()\n" +
      "req = urllib.request.Request(\n" +
      "    " + JSON.stringify(server.endpoint) + ",\n" +
      "    data=body,\n" +
      "    method=\"POST\",\n" +
      "    headers={\n" +
      "        \"Content-Type\": \"application/json\",\n" +
      "        \"Accept\": \"application/json, text/event-stream\",\n" +
      "        \"User-Agent\": \"mcp-sandbox/1.0\",\n" +
      "    },\n" +
      ")\n" +
      "with urllib.request.urlopen(req, timeout=30) as res:\n" +
      "    print(res.read().decode())";
  }

  function parseRpcBody(text, contentType) {
    try {
      if (/text\/event-stream/i.test(contentType) || /^\s*(event|data):/m.test(text)) {
        var lines = text.split(/\r?\n/);
        var last = null;
        for (var i = 0; i < lines.length; i++) {
          if (lines[i].indexOf("data:") === 0) {
            var payload = lines[i].slice(5).trim();
            if (payload) {
              try { last = JSON.parse(payload); } catch (e) {}
            }
          }
        }
        if (last) return last;
      }
      return JSON.parse(text);
    } catch (e) {
      return null;
    }
  }

  function payloadOf(result) {
    if (!result) return null;
    if (result.structuredContent && typeof result.structuredContent === "object") return result.structuredContent;
    if (Array.isArray(result.content)) {
      for (var i = 0; i < result.content.length; i++) {
        var c = result.content[i];
        if (c && c.type === "text" && typeof c.text === "string") {
          try {
            var p = JSON.parse(c.text);
            if (p && typeof p === "object") return p;
          } catch (e) {}
        }
      }
    }
    return null;
  }

  /* ---------- calling ---------- */
  function setRunBusy(busy) {
    var btn = $("run-call");
    btn.disabled = busy;
    btn.textContent = "";
    var icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("width", "14");
    icon.setAttribute("height", "14");
    icon.setAttribute("viewBox", "0 0 16 16");
    icon.setAttribute("aria-hidden", "true");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", "M4 2.8v10.4L13 8z");
    path.setAttribute("fill", "currentColor");
    icon.appendChild(path);
    btn.appendChild(icon);
    btn.appendChild(document.createTextNode(busy ? "Running…" : " Run tools/call"));
  }

  function runCall() {
    var args = collectArgs();
    if (!args) return;
    var server = activeServer();
    var tool = activeTool();
    if (!server || !tool) return;
    var request = buildRpcRequest(args);
    state.lastRequest = request;
    state.rpcId = 1;
    state.lastResult = null;
    state.respTab = "pretty";
    setRespTab("pretty");
    clearResponseSummary();
    setRunBusy(true);
    renderMetaChips([{ text: "sending…", tone: "warn" }]);
    $("response-body").innerHTML = '<p class="response-empty">POST ' + esc(server.endpoint) + ' — waiting for a response from this browser…</p>';
    $("response-summary").innerHTML = "";

    var started = performance.now();
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, FETCH_TIMEOUT_MS);

    fetch(server.endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream"
      },
      body: JSON.stringify(request),
      signal: controller.signal,
      cache: "no-store",
      credentials: "omit",
      mode: "cors"
    }).then(function (res) {
      clearTimeout(timer);
      return res.text().then(function (text) {
        var elapsed = Math.round(performance.now() - started);
        var bytes = new TextEncoder().encode(text).length;
        var parsed = parseRpcBody(text, res.headers.get("content-type") || "");
        if (res.ok && parsed && parsed.result) {
          state.lastResult = { kind: "live", status: res.status, text: text, parsed: parsed, elapsed: elapsed, bytes: bytes };
          state.liveStatus[server.id] = {
            state: "live",
            ms: elapsed,
            serverName: (parsed.result && parsed.result.serverInfo && parsed.result.serverInfo.name) || server.id,
            version: (parsed.result && parsed.result.serverInfo && parsed.result.serverInfo.version) || server.version
          };
        } else if (parsed && parsed.error) {
          state.lastResult = { kind: "rpcerror", status: res.status, text: text, parsed: parsed, elapsed: elapsed, bytes: bytes };
        } else {
          state.lastResult = { kind: "http", status: res.status, text: text, parsed: parsed, elapsed: elapsed, bytes: bytes };
        }
        finishRun();
      });
    }).catch(function (err) {
      clearTimeout(timer);
      var elapsed = Math.round(performance.now() - started);
      var timedOut = err && err.name === "AbortError";
      state.lastResult = {
        kind: timedOut ? "timeout" : "blocked",
        errorName: (err && err.name) || "Error",
        errorMessage: (err && err.message) || String(err),
        elapsed: elapsed
      };
      if (!timedOut) {
        state.liveStatus[server.id] = {
          state: "blocked",
          reason: "fetch failed (" + ((err && err.message) || "network error") + ") — no readable response"
        };
      }
      finishRun();
    });
  }

  function finishRun() {
    setRunBusy(false);
    renderServerCard();
    renderResponse();
    if (window.matchMedia("(max-width: 1180px)").matches) {
      var rp = $("response-panel");
      if (rp && rp.scrollIntoView) rp.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  /* ---------- response rendering ---------- */
  function renderMetaChips(chips) {
    var wrap = $("response-meta");
    wrap.innerHTML = "";
    (chips || []).forEach(function (c) {
      var s = document.createElement("span");
      s.className = "chip";
      if (c.tone) s.dataset.tone = c.tone;
      if (c.href) {
        var a = document.createElement("a");
        a.href = c.href;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = c.text;
        s.appendChild(a);
      } else {
        s.textContent = c.text;
      }
      wrap.appendChild(s);
    });
  }

  function clearResponseSummary() { $("response-summary").innerHTML = ""; }

  function renderInitialResponse() {
    renderMetaChips([]);
    clearResponseSummary();
    var body = $("response-body");
    body.innerHTML = '<p class="response-empty">No call yet. Choose a tool, adjust the arguments, then press <strong>Run tools/call</strong>.</p>' +
      '<p class="response-empty-sub">The request goes straight from this page to the live endpoint. If the endpoint blocks browser calls with CORS, you will see the exact error and a terminal command for the same call — never a simulated result.</p>';
  }

  function setRespTab(tab) {
    state.respTab = tab;
    $("resp-tab-pretty").setAttribute("aria-pressed", String(tab === "pretty"));
    $("resp-tab-raw").setAttribute("aria-pressed", String(tab === "raw"));
    $("resp-tab-request").setAttribute("aria-pressed", String(tab === "request"));
    renderResponse();
  }

  function renderResponse() {
    var body = $("response-body");
    var r = state.lastResult;
    var server = activeServer();
    var tool = activeTool();
    if (!server || !tool) return;

    if (state.respTab === "request") {
      renderRequestTab();
      return;
    }
    if (!r) { renderInitialResponse(); return; }

    if (state.respTab === "raw") {
      renderRawTab(r);
      return;
    }

    /* Pretty tab */
    if (r.kind === "live") {
      var result = r.parsed.result || {};
      var chips = [
        { text: "HTTP " + r.status, tone: "ok" },
        { text: r.elapsed + " ms" },
        { text: formatBytes(r.bytes) },
        { text: "live", tone: "ok" }
      ];
      var isError = result.isError === true;
      chips.push({ text: "isError: " + isError, tone: isError ? "warn" : "ok" });
      var payload = payloadOf(result);
      if (payload && payload.receipt && payload.receipt.id) {
        chips.push({ text: "receipt " + payload.receipt.id });
      }
      renderMetaChips(chips);
      renderSummary(tool, result, payload, isError);
      var pretty = JSON.stringify(r.parsed, null, 2);
      body.innerHTML = '<pre class="code-block"><code>' + highlightJson(pretty) + "</code></pre>";
      return;
    }

    if (r.kind === "rpcerror") {
      var errObj = (r.parsed && r.parsed.error) || {};
      renderMetaChips([
        { text: "HTTP " + r.status, tone: "err" },
        { text: r.elapsed + " ms" },
        { text: formatBytes(r.bytes) },
        { text: "JSON-RPC error " + (errObj.code != null ? errObj.code : ""), tone: "err" }
      ]);
      clearResponseSummary();
      body.innerHTML = '<p class="block-notice-head">The server returned a JSON-RPC error</p>' +
        '<pre class="code-block"><code>' + highlightJson(JSON.stringify(r.parsed, null, 2)) + "</code></pre>";
      return;
    }

    if (r.kind === "http") {
      renderMetaChips([
        { text: "HTTP " + r.status, tone: "err" },
        { text: r.elapsed + " ms" },
        { text: formatBytes(r.bytes) }
      ]);
      clearResponseSummary();
      body.innerHTML = '<p class="block-notice-head">Unexpected HTTP response</p>' +
        '<pre class="code-block"><code>' + esc(r.text || "(empty body)") + "</code></pre>";
      return;
    }

    if (r.kind === "timeout") {
      renderMetaChips([
        { text: "no response", tone: "err" },
        { text: r.elapsed + " ms" },
        { text: "timeout", tone: "warn" }
      ]);
      clearResponseSummary();
      body.innerHTML = '<div class="block-notice">' +
        '<p class="block-notice-head">Request timed out after ' + Math.round(FETCH_TIMEOUT_MS / 1000) + " s</p>" +
        "<p>No response arrived from <code>" + esc(server.endpoint) + "</code>. Nothing is simulated — the pane stays empty until a server answers.</p>" +
        renderTerminalSnippets(server, state.lastRequest, "") +
        "</div>";
      wireCopyButtons(body);
      return;
    }

    /* blocked */
    var cors = server.cors || {};
    renderMetaChips([
      { text: "no response — blocked in browser", tone: "err" },
      { text: r.elapsed + " ms to fail" },
      { text: "CORS", tone: "warn" }
    ]);
    clearResponseSummary();
    var measured = cors.browser_callable
      ? "Snapshot measured Access-Control-Allow-Origin as allowed; the request still failed in this browser (" + esc(r.errorName) + ": " + esc(r.errorMessage) + ")."
      : "Measured " + esc(state.snapshot.generated_at_label) + " for origin " + esc(cors.tested_origin || "https://tlschs10038.github.io") +
        ": preflight OPTIONS returned HTTP " + esc(String(cors.options_status)) +
        " and neither response carried Access-Control-Allow-Origin.";
    body.innerHTML = '<div class="block-notice">' +
      '<p class="block-notice-head">No response — the browser blocked this request (CORS)</p>' +
      "<p><code>fetch()</code> to <code>" + esc(server.endpoint) + "</code> failed after " + r.elapsed + " ms with <code>" + esc(r.errorName) + ": " + esc(r.errorMessage) + "</code>. The page received no readable response, so no result is shown.</p>" +
      '<pre class="kv">' + measured + "</pre>" +
      "<p>Run the exact same <code>tools/call</code> from a terminal — either command works right now:</p>" +
      renderTerminalSnippets(server, state.lastRequest, "") +
      "<p>This page switches to <strong>Live</strong> on its own once the endpoint sends <code>Access-Control-Allow-Origin</code> for <code>https://tlschs10038.github.io</code>. The <em>Request</em> tab shows the JSON body that was prepared.</p>" +
      "</div>";
    wireCopyButtons(body);
  }

  function renderTerminalSnippets(server, request, labelPrefix) {
    if (!request) return "";
    var curl = curlSnippet(server, request);
    var py = pythonSnippet(server, request);
    return '<div class="code-head"><h4>' + esc(labelPrefix || "") + "cURL</h4>" +
      '<button type="button" class="btn btn-small" data-copy="curl">Copy cURL</button></div>' +
      '<pre class="code-block"><code>' + esc(curl) + "</code></pre>" +
      '<h4>Python 3 (standard library)</h4>' +
      '<pre class="code-block"><code>' + esc(py) + "</code></pre>";
  }

  function wireCopyButtons(container) {
    Array.prototype.forEach.call(container.querySelectorAll("[data-copy]"), function (btn) {
      btn.addEventListener("click", function () {
        var kind = btn.dataset.copy;
        var server = activeServer();
        if (kind === "curl" && state.lastRequest) copyText(curlSnippet(server, state.lastRequest), "cURL command");
        else if (kind === "request" && state.lastRequest) copyText(JSON.stringify(state.lastRequest, null, 2), "request JSON");
      });
    });
  }

  function renderSummary(tool, result, payload, isError) {
    var wrap = $("response-summary");
    var rows = [];
    if (payload && typeof payload === "object") {
      if (payload.receipt && payload.receipt.id) {
        rows.push(["receipt", "<code>" + esc(payload.receipt.id) + "</code>" + (payload.receipt.as_of ? " · as_of <code>" + esc(payload.receipt.as_of) + "</code>" : "")]);
      }
      if (typeof payload.source_page === "string" && /^https?:\/\//.test(payload.source_page)) {
        rows.push(["source_page", '<a href="' + esc(payload.source_page) + '" target="_blank" rel="noopener">' + esc(payload.source_page) + "</a>"]);
      }
      if (typeof payload.human_page === "string" && /^https?:\/\//.test(payload.human_page)) {
        var utm = [];
        try {
          var hu = new URL(payload.human_page);
          ["utm_source", "utm_medium", "utm_campaign"].forEach(function (k) {
            if (hu.searchParams.get(k)) utm.push(k + "=" + hu.searchParams.get(k));
          });
        } catch (e) {}
        rows.push(["human_page", '<a href="' + esc(payload.human_page) + '" target="_blank" rel="noopener">' + esc(payload.human_page) + "</a>" +
          '<span class="summary-note">Handoff link for the person · ' + (utm.length ? esc(utm.join(" · ")) : "no UTM parameters") + "</span>"]);
      }
      if (isError && payload.error && typeof payload.error === "object") {
        rows.push(["error", '<span class="chip" data-tone="warn">' + esc(payload.error.code || "error") + "</span>" +
          (payload.error.message ? " " + esc(payload.error.message) : "")]);
      }
      if (payload.status != null) {
        var st = String(payload.status);
        var notJudged = st === "unsupported_country" || st === "not_applicable";
        var toneValid = payload.valid_format === false || notJudged || /invalid|error/i.test(st) ? "warn" : "ok";
        rows.push(["status", '<span class="chip" data-tone="' + toneValid + '">' + esc(st) + "</span>"]);
      }
      if (Object.prototype.hasOwnProperty.call(payload, "valid_format")) {
        var vf = payload.valid_format;
        if (vf === true) {
          rows.push(["valid_format", '<span class="chip" data-tone="ok">true</span>']);
        } else if (vf === false) {
          rows.push(["valid_format", '<span class="chip" data-tone="warn">false</span> — the input does not match the format']);
        } else {
          rows.push(["valid_format", '<span class="chip" data-tone="warn">null</span> — not judged (do not report this input as invalid)']);
        }
      }
      if (payload.masked != null) rows.push(["masked", "<code>" + esc(String(payload.masked)) + "</code>"]);
      if (tool && tool.outputSchema && !isError) {
        var check = checkOutputSchema(payload, tool.outputSchema);
        var detail;
        var tone;
        if (check.ok) {
          tone = "ok";
          detail = "<span class=\"chip\" data-tone=\"ok\">structuredContent matches</span> · " +
            (check.requiredCount ? check.requiredCount + "/" + check.requiredCount + " required present · " : "") +
            check.typed + "/" + check.checked + " typed fields match";
        } else {
          tone = "warn";
          var bits = [];
          if (check.missing.length) bits.push("missing " + check.missing.map(function (k) { return "<code>" + esc(k) + "</code>"; }).join(", "));
          if (check.mismatch.length) bits.push("type mismatch " + check.mismatch.map(function (m) { return "<code>" + esc(m.key) + "</code> (" + esc(m.type) + ")"; }).join(", "));
          detail = '<span class="chip" data-tone="warn">structuredContent mismatch</span> — ' + bits.join(" · ");
        }
        rows.push(["outputSchema", detail]);
      }
    }
    if (isError) rows.unshift(["isError", '<span class="chip" data-tone="warn">true — the tool reported an error; see the response below</span>']);
    if (!rows.length) {
      wrap.innerHTML = "";
      return;
    }
    wrap.innerHTML = '<dl class="summary-box">' + rows.map(function (r) {
      return '<div class="summary-row"><dt>' + esc(r[0]) + "</dt><dd>" + r[1] + "</dd></div>";
    }).join("") + "</dl>";
  }

  /* Lightweight check of structuredContent against a tool's outputSchema:
   * top-level type=object, required keys present, declared property types match. */
  function schemaTypeOk(value, type) {
    var types = Array.isArray(type) ? type : [type];
    for (var i = 0; i < types.length; i++) {
      var t = types[i];
      if (t === "null" && value === null) return true;
      if (t === "string" && typeof value === "string") return true;
      if (t === "number" && typeof value === "number" && isFinite(value)) return true;
      if (t === "integer" && typeof value === "number" && Math.floor(value) === value) return true;
      if (t === "boolean" && typeof value === "boolean") return true;
      if (t === "array" && Array.isArray(value)) return true;
      if (t === "object" && value !== null && typeof value === "object" && !Array.isArray(value)) return true;
      if (Array.isArray(t)) {
        if (schemaTypeOk(value, t)) return true;
      }
    }
    return false;
  }

  function checkOutputSchema(payload, schema) {
    var out = { ok: true, checked: 0, typed: 0, requiredCount: 0, missing: [], mismatch: [] };
    if (!schema || typeof schema !== "object") return out;
    if (schema.type && !schemaTypeOk(payload, schema.type)) {
      out.ok = false;
      out.mismatch.push({ key: "(root)", type: JSON.stringify(schema.type) });
      return out;
    }
    var required = Array.isArray(schema.required) ? schema.required : [];
    out.requiredCount = required.length;
    required.forEach(function (key) {
      if (!(key in payload) || payload[key] === undefined) out.missing.push(key);
    });
    var props = (schema.properties && typeof schema.properties === "object") ? schema.properties : {};
    Object.keys(props).forEach(function (key) {
      if (!(key in payload) || payload[key] === undefined) return;
      var spec = props[key] || {};
      if (!spec.type) return;
      out.checked += 1;
      if (schemaTypeOk(payload[key], spec.type)) out.typed += 1;
      else {
        out.ok = false;
        out.mismatch.push({ key: key, type: JSON.stringify(spec.type) });
      }
    });
    if (out.missing.length) out.ok = false;
    return out;
  }

  function renderRawTab(r) {
    var body = $("response-body");
    if (r.kind === "live" || r.kind === "rpcerror" || r.kind === "http") {
      body.innerHTML = '<pre class="code-block"><code>' + esc(r.text || "") + "</code></pre>";
      return;
    }
    if (r.kind === "timeout") {
      body.innerHTML = '<p class="response-empty">No response body — the request timed out after ' + Math.round(FETCH_TIMEOUT_MS / 1000) + " s. Nothing was received.</p>";
      return;
    }
    body.innerHTML = '<p class="response-empty">No response body — the browser blocked the request before a readable response existed (' + esc(r.errorName) + ": " + esc(r.errorMessage) + ").</p>";
  }

  function renderRequestTab() {
    var body = $("response-body");
    var req = state.lastRequest;
    var isSent = !!req && !!state.lastResult;
    if (!req) {
      var args = collectArgsSilently();
      if (!args) {
        body.innerHTML = '<p class="response-empty">The current form has errors or incomplete required fields, so there is no request to show yet.</p>';
        return;
      }
      req = buildRpcRequest(args);
    }
    var server = activeServer();
    body.innerHTML =
      '<div class="code-head"><h4>' + (isSent ? "Request sent (JSON-RPC 2.0)" : "Draft request (not sent yet)") + "</h4>" +
      '<button type="button" class="btn btn-small" data-copy="curl">Copy cURL</button>' +
      '<button type="button" class="btn btn-small" data-copy="request-now">Copy JSON</button></div>' +
      '<pre class="code-block"><code>' + highlightJson(JSON.stringify(req, null, 2)) + "</code></pre>" +
      '<p class="response-empty-sub">POST <code>' + esc(server.endpoint) + "</code> · headers: Content-Type: application/json · Accept: application/json, text/event-stream</p>";
    var copyNow = body.querySelector('[data-copy="request-now"]');
    if (copyNow) {
      copyNow.addEventListener("click", function () {
        copyText(JSON.stringify(req, null, 2), "request JSON");
      });
    }
    var copyCurl = body.querySelector('[data-copy="curl"]');
    if (copyCurl) {
      copyCurl.addEventListener("click", function () {
        copyText(curlSnippet(server, req), "cURL command");
      });
    }
  }

  function collectArgsSilently() {
    if (state.editorMode === "raw") {
      try {
        var p = JSON.parse($("raw-input").value || "{}");
        if (p && typeof p === "object" && !Array.isArray(p)) return p;
      } catch (e) {}
      return null;
    }
    var tool = activeTool();
    if (!tool) return null;
    var props = (tool.inputSchema && tool.inputSchema.properties) || {};
    var required = (tool.inputSchema && tool.inputSchema.required) || [];
    var args = {};
    var bad = false;
    controlsOfForm().forEach(function (el) {
      var key = el.dataset.key;
      var type = el.dataset.type;
      if (type === "boolean") { args[key] = !!el.checked; return; }
      var raw = el.value;
      if (raw === "" || raw == null) return;
      if (type === "integer" || type === "number") {
        var n = Number(raw);
        if (!isFinite(n)) { bad = true; return; }
        args[key] = n;
      } else if (type === "array") {
        if (raw.trim().charAt(0) === "[") {
          try { args[key] = JSON.parse(raw); } catch (e) { bad = true; }
        } else {
          args[key] = raw.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
        }
      } else if (type === "object") {
        try { args[key] = JSON.parse(raw); } catch (e) { bad = true; }
      } else {
        args[key] = raw;
      }
    });
    required.forEach(function (k) {
      if (args[k] === undefined || args[k] === "" || (Array.isArray(args[k]) && !args[k].length)) bad = true;
    });
    return bad ? null : args;
  }

  /* ---------- live probe ---------- */
  function probeLive() {
    var server = activeServer();
    if (!server) return;
    state.liveStatus[server.id] = { state: "checking" };
    renderServerCard();
    var started = performance.now();
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, FETCH_TIMEOUT_MS);
    fetch(server.endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "initialize",
        params: {
          protocolVersion: PROTOCOL_VERSION,
          capabilities: {},
          clientInfo: { name: "mcp-sandbox", version: "1.0.0" }
        }
      }),
      signal: controller.signal,
      cache: "no-store",
      credentials: "omit",
      mode: "cors"
    }).then(function (res) {
      clearTimeout(timer);
      return res.text().then(function (text) {
        var ms = Math.round(performance.now() - started);
        var parsed = res.ok ? parseRpcBody(text, res.headers.get("content-type") || "") : null;
        if (res.ok && parsed && parsed.result && parsed.result.serverInfo) {
          state.liveStatus[server.id] = {
            state: "live",
            ms: ms,
            serverName: parsed.result.serverInfo.name || server.id,
            version: parsed.result.serverInfo.version || server.version
          };
        } else {
          state.liveStatus[server.id] = {
            state: "blocked",
            reason: "initialize returned an unexpected response (HTTP " + res.status + ")"
          };
        }
        renderServerCard();
      });
    }).catch(function (err) {
      clearTimeout(timer);
      var timedOut = err && err.name === "AbortError";
      state.liveStatus[server.id] = {
        state: "blocked",
        reason: timedOut
          ? "initialize timed out after " + Math.round(FETCH_TIMEOUT_MS / 1000) + " s"
          : "fetch failed (" + ((err && err.message) || "network error") + ") — CORS or network block, no readable response"
      };
      renderServerCard();
    });
  }

  /* ---------- connect section ---------- */
  function renderClientTabs() {
    var wrap = $("client-tabs");
    wrap.innerHTML = "";
    CLIENT_LIST.forEach(function (c) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "seg-btn";
      btn.setAttribute("aria-pressed", String(c.id === state.clientId));
      btn.textContent = c.name;
      btn.addEventListener("click", function () {
        state.clientId = c.id;
        renderClientTabs();
        renderConfig();
      });
      wrap.appendChild(btn);
    });
  }

  function currentClient() {
    for (var i = 0; i < CLIENT_LIST.length; i++) if (CLIENT_LIST[i].id === state.clientId) return CLIENT_LIST[i];
    return CLIENT_LIST[0];
  }

  function configForCurrent() {
    var server = activeServer();
    var client = currentClient();
    return { server: server, client: client, config: client.config(server.id, server.endpoint) };
  }

  function renderConfig() {
    var c = configForCurrent();
    $("config-file").textContent = c.client.file;
    $("config-code").innerHTML = highlightJson(JSON.stringify(c.config, null, 2));
    $("config-note").textContent = c.client.note(c.server.id, c.server.endpoint);
  }

  function renderEndpointCards() {
    var wrap = $("endpoint-cards");
    wrap.innerHTML = "";
    state.snapshot.servers.forEach(function (server) {
      var card = document.createElement("article");
      card.className = "endpoint-card";
      var h3 = document.createElement("h3");
      h3.appendChild(document.createTextNode(server.title + " "));
      var v = document.createElement("span");
      v.className = "version-tag";
      v.textContent = "v" + (server.version || "?");
      h3.appendChild(v);
      var c = document.createElement("span");
      c.className = "version-tag";
      c.textContent = server.tools.length + " tools";
      h3.appendChild(c);
      card.appendChild(h3);

      var url = document.createElement("p");
      url.className = "ep-url";
      var code = document.createElement("code");
      code.textContent = server.endpoint;
      url.appendChild(code);
      card.appendChild(url);

      var desc = document.createElement("p");
      desc.className = "ep-desc";
      desc.textContent = SERVER_NOTES[server.id] || server.instructions || "";
      card.appendChild(desc);

      var reg = server.registry || {};
      if (reg.latest_version) {
        var regDesc = document.createElement("p");
        regDesc.className = "ep-desc ep-registry";
        regDesc.textContent = String(reg.latest_version) === String(server.version)
          ? "MCP Registry latest: v" + reg.latest_version + " · matches live"
          : "MCP Registry latest: v" + reg.latest_version + " · live endpoint: v" + server.version;
        card.appendChild(regDesc);
      }

      var actions = document.createElement("div");
      actions.className = "ep-actions";
      var copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-small";
      copyBtn.textContent = "Copy endpoint";
      copyBtn.addEventListener("click", function () { copyText(server.endpoint, server.title + " endpoint"); });
      actions.appendChild(copyBtn);
      var tryBtn = document.createElement("button");
      tryBtn.type = "button";
      tryBtn.className = "btn btn-small";
      tryBtn.textContent = "Open in console";
      tryBtn.addEventListener("click", function () {
        switchServer(server.id);
        var wc = document.querySelector(".console");
        if (wc && wc.scrollIntoView) wc.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      actions.appendChild(tryBtn);
      if (server.id === "korea-tools" && server.repo) {
        var link = document.createElement("a");
        link.className = "btn btn-small";
        link.href = server.repo;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = "GitHub";
        actions.appendChild(link);
      }
      card.appendChild(actions);
      wrap.appendChild(card);
    });
  }

  function renderConnect() {
    renderClientTabs();
    renderConfig();
    updateModePill();
  }

  /* ---------- limits copy from snapshot ---------- */
  function renderLimits() {
    var snap = state.snapshot;
    var s = snap.servers[0];
    var blocked = snap.servers.every(function (x) { return !(x.cors && x.cors.browser_callable); });
    var note = $("cors-note");
    if (blocked) {
      var parts = snap.servers.map(function (x) {
        return x.title + ": OPTIONS " + ((x.cors && x.cors.options_status) != null ? x.cors.options_status : "?") + ", Access-Control-Allow-Origin " + ((x.cors && (x.cors.post_allow_origin || x.cors.options_allow_origin)) || "absent");
      });
      note.textContent = "Snapshot check " + snap.generated_at_label + " from origin " + (s.cors && s.cors.tested_origin ? s.cors.tested_origin : "https://tlschs10038.github.io") +
        " — " + parts.join(" · ") + ". So the servers currently do not allow browser reads from this origin, and the Response pane shows the real network error plus terminal commands instead of a result. This page attempts a real POST from your browser and displays a result only if the server returns a readable JSON-RPC response.";
    } else {
      note.textContent = "Snapshot check " + snap.generated_at_label + " found Access-Control-Allow-Origin present, so browser calls can run live. The Response pane still shows a result only when a real JSON-RPC response comes back.";
    }
    $("limits-snapshot").textContent = snap.generated_at_label;
    $("limits-protocol").textContent = snap.protocol_version || PROTOCOL_VERSION;
  }

  /* ---------- static wiring ---------- */
  function wireStatic() {
    $("tool-search").addEventListener("input", function (e) {
      state.filter = e.target.value || "";
      renderToolList();
    });
    $("probe-live").addEventListener("click", probeLive);
    $("copy-endpoint").addEventListener("click", function () {
      var server = activeServer();
      if (server) copyText(server.endpoint, server.title + " endpoint");
    });
    $("run-call").addEventListener("click", runCall);
    $("copy-curl").addEventListener("click", function () {
      var args = collectArgs();
      if (!args) return;
      var server = activeServer();
      var req = buildRpcRequest(args);
      state.lastRequest = req;
      copyText(curlSnippet(server, req), "cURL command");
    });
    $("copy-config").addEventListener("click", function () {
      var c = configForCurrent();
      copyText(JSON.stringify(c.config, null, 2), c.client.name + " MCP config (" + c.server.title + ")");
    });
    $("copy-config-main").addEventListener("click", function () {
      var c = configForCurrent();
      copyText(JSON.stringify(c.config, null, 2), c.client.name + " MCP config (" + c.server.title + ")");
    });
    $("reset-form").addEventListener("click", function () {
      resetFormToDefaults();
      toast("Reset to schema defaults");
    });
    $("mode-form").addEventListener("click", function () { setEditorMode("form"); });
    $("mode-raw").addEventListener("click", function () { setEditorMode("raw"); });
    $("resp-tab-pretty").addEventListener("click", function () { setRespTab("pretty"); });
    $("resp-tab-raw").addEventListener("click", function () { setRespTab("raw"); });
    $("resp-tab-request").addEventListener("click", function () { setRespTab("request"); });
    $("raw-input").addEventListener("input", function () {
      showRawError("");
      markEdited();
    });
    $("call-form").addEventListener("submit", function (e) {
      e.preventDefault();
      runCall();
    });
  }

  /* ---------- boot ---------- */
  function pickInitialTool() {
    var hash = (location.hash || "").replace(/^#/, "");
    var wanted = null;
    hash.split("&").forEach(function (part) {
      var kv = part.split("=");
      if (kv[0] === "tool" && kv[1]) {
        try { wanted = decodeURIComponent(kv[1]); } catch (e) { wanted = kv[1]; }
      }
    });
    if (wanted) {
      for (var i = 0; i < state.snapshot.servers.length; i++) {
        var s = state.snapshot.servers[i];
        for (var j = 0; j < s.tools.length; j++) {
          if (s.tools[j].name === wanted) {
            state.serverId = s.id;
            state.toolName = wanted;
            return;
          }
        }
      }
    }
    state.serverId = state.snapshot.servers[0].id;
    state.toolName = state.snapshot.servers[0].tools[0] ? state.snapshot.servers[0].tools[0].name : null;
  }

  function boot() {
    wireStatic();
    fetch("tools-snapshot.json", { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (snap) {
        state.snapshot = snap;
        state.snapshot.servers.forEach(function (s) {
          state.liveStatus[s.id] = state.liveStatus[s.id] || { state: "unknown" };
        });
        $("workspace-empty").hidden = true;
        $("workspace-content").hidden = false;
        $("stat-servers").textContent = String(snap.servers.length);
        $("stat-tools").textContent = String(toolsTotal());
        $("stat-snapshot").textContent = snap.generated_at_label;
        pickInitialTool();
        renderServerTabs();
        renderServerCard();
        renderToolList();
        renderEndpointCards();
        renderLimits();
        if (state.toolName) selectTool(state.toolName, { updateHash: false });
        renderConnect();
      })
      .catch(function (err) {
        $("workspace-empty").hidden = false;
        $("workspace-content").hidden = true;
        $("workspace-empty").innerHTML = '<p>Could not load <code>tools-snapshot.json</code> (' + esc(err.message) + '). If you opened this file directly from disk, serve the folder over HTTP — for example <code>python3 -m http.server</code> — and reload.</p>';
        $("stat-snapshot").textContent = "unavailable";
        $("tool-list").innerHTML = '<p class="empty-list">Snapshot unavailable.</p>';
        $("tool-count").textContent = "0 tools";
      });

    window.addEventListener("hashchange", function () {
      if (!state.snapshot) return;
      var before = state.toolName;
      var savedServer = state.serverId;
      var savedLive = JSON.parse(JSON.stringify(state.liveStatus));
      pickInitialTool();
      state.liveStatus = savedLive;
      if (state.toolName && state.toolName !== before) {
        if (state.serverId !== savedServer) { renderServerTabs(); renderServerCard(); renderConnect(); }
        selectTool(state.toolName, { updateHash: false });
      }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
