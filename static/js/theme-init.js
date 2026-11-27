// Runs before first paint (loaded synchronously in <head>) to avoid a theme flash.
(function () {
  try {
    var pref = localStorage.getItem('clarity-theme') || 'dark';
    var theme = pref === 'system' ? (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : pref;
    document.documentElement.setAttribute('data-theme', theme);
    if (theme === 'light') document.getElementById('hljs-theme') && (document.getElementById('hljs-theme').href = '/static/vendor/hljs-light.css');
  } catch (e) { /* storage unavailable: keep default dark theme */ }
})();
