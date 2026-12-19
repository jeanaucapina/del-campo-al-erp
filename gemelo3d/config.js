// Generado por herramientas/ip_plc.py: IP actual del Heltec planta (PLC EB-01). No editar a mano.
// "sim" = simulador del PLC en Docker (plc-sim, http://localhost:8700).
window.PLC_IP = "sim";
// Sustituye la IP de referencia en textos y enlaces de la página.
window.addEventListener('DOMContentLoaded', function () {
  var V = '192.168.1.100', N = window.PLC_IP === 'sim' ? 'localhost:8700' : window.PLC_IP; if (!N || N === V) return;
  var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), t;
  while ((t = w.nextNode())) if (t.nodeValue.indexOf(V) >= 0) t.nodeValue = t.nodeValue.split(V).join(N);
  document.querySelectorAll('[href*="' + V + '"],[data-c*="' + V + '"]').forEach(function (e) {
    ['href', 'data-c'].forEach(function (a) { var x = e.getAttribute(a); if (x) e.setAttribute(a, x.split(V).join(N)); });
  });
});
