// Small vanilla JS helpers for the input form: add/remove SOF rows and ports,
// toggle fields that depend on a select. No framework, no build step.
(function () {
  "use strict";
  var ports = document.getElementById("ports");
  if (!ports) return;

  function fromTemplate(id, index) {
    var html = document.getElementById(id).innerHTML.replace(/__i__/g, index);
    var holder = document.createElement(id === "row-tpl" ? "tbody" : "div");
    holder.innerHTML = html.trim();
    return holder.firstElementChild;
  }

  function syncPort(port) {
    var mode = port.querySelector(".js-allowed-mode").value;
    port.querySelectorAll(".mode-hours").forEach(function (el) { el.hidden = mode !== "hours"; });
    port.querySelectorAll(".mode-rate").forEach(function (el) { el.hidden = mode !== "rate"; });
    var removable = ports.querySelectorAll(".port").length > 1;
    ports.querySelectorAll(".js-del-port").forEach(function (b) { b.hidden = !removable; });
  }

  function syncPreset() {
    var sel = document.getElementById("terms_preset");
    document.getElementById("custom-window").hidden = sel.value !== "CUSTOM";
  }

  ports.addEventListener("click", function (ev) {
    var t = ev.target;
    var port = t.closest(".port");
    if (t.classList.contains("js-add-row")) {
      var body = port.querySelector(".js-events");
      var row = fromTemplate("row-tpl", port.dataset.index);
      var rows = body.querySelectorAll(".ev-row");
      if (rows.length) {  // start the new row where the previous one ended
        var prevEnd = rows[rows.length - 1].querySelector('input[name$="-ev_end"]').value;
        row.querySelector('input[name$="-ev_start"]').value = prevEnd;
      }
      body.appendChild(row);
      row.querySelector('input[name$="-ev_end"]').focus();
    } else if (t.classList.contains("js-del-row")) {
      t.closest("tr").remove();
    } else if (t.classList.contains("js-del-port")) {
      port.remove();
      ports.querySelectorAll(".port").forEach(syncPort);
    }
  });

  ports.addEventListener("change", function (ev) {
    if (ev.target.classList.contains("js-allowed-mode")) syncPort(ev.target.closest(".port"));
  });

  document.getElementById("add-port").addEventListener("click", function () {
    var next = 0;
    ports.querySelectorAll(".port").forEach(function (p) { next = Math.max(next, Number(p.dataset.index) + 1); });
    var port = fromTemplate("port-tpl", next);
    ports.appendChild(port);
    ports.querySelectorAll(".port").forEach(syncPort);
    port.querySelector('input[type="text"]').focus();
  });

  document.getElementById("terms_preset").addEventListener("change", syncPreset);
  ports.querySelectorAll(".port").forEach(syncPort);
  syncPreset();
})();
