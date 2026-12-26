// Todas las peticiones de esta interfaz llevan la cabecera X-Splitter: el servidor rechaza las que llegan sin
// ella, y otra web no puede añadirla (CORS), así que no puede lanzar exportaciones ni cerrar el servidor.
(() => {
  const fetchOriginal = window.fetch.bind(window);
  window.fetch = (url, opts = {}) => {
    const headers = new Headers(opts.headers || {});
    headers.set("X-Splitter", "1");
    return fetchOriginal(url, { ...opts, headers });
  };
})();
