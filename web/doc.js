// Live response in the documentation (a plain GET of the API; nothing is sent).
(function () {
  var target = document.getElementById("direct");
  fetch("/deneigement/v1/cities/la-prairie/tonight", { cache: "no-store" })
    .then(function (r) { return r.json(); })
    .then(function (n) { target.textContent = JSON.stringify(n, null, 2); })
    .catch(function () { target.textContent = document.documentElement.lang.indexOf("fr") === 0 ? "Indisponible pour le moment." : "Unavailable right now."; });
})();
