"""El porcentaje de verificacion del parking, en su pantalla aparte.

Pedido suyo (28-11-2026): *"en el software tengo una barra que va subiendo el porcentaje
segun los operadores van verificando. Me gustaria que los operadores tambien puedan ver el
porcentaje"*. Pantalla aparte, porque en la principal no queda alto: se abre tocando VIVE
QUINTAY. Barra en porcentaje, autos totales y verificados, y color, icono y mensaje segun
si la verificacion va baja, media o alta. Al ver las capturas: *"cambiar la palabra patio
por parking"*.

LO QUE TIENE QUE CALZAR CON LA CAJA (vqspa/gui/barra_verificacion.py y su prueba):
  - Cuentan los autos que siguen en el parking: un ticket FINALIZADO ya se fue, y un pase
    con la salida marcada en terreno tambien. Un auto de otro dia que sigue adentro, cuenta.
  - Verificado es lo que la tarjeta muestra verificado: la verificacion de ESTA estadia.
  - El porcentaje va hacia abajo: 199 de 200 es 99 %, nunca 100 % con un auto sin ver.

Usa la misma maquinaria que `probar_sin_senal.py`: Chrome sin ventana, el Verificador en
localhost, Firestore y el inicio de sesion bloqueados y la sesion simulada. NADA LLEGA A LA
NUBE. El otro telefono es una segunda pestana del mismo perfil, como en probar_sugerencias.

    <python con playwright> probar_porcentaje.py [carpeta para las capturas]
"""
import os
import shutil
import sys
import tempfile

import probar_sin_senal as base
import probar_sugerencias as sug
from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

TELEFONO = {"width": 412, "height": 915}
anota = base.anota
crear, cambiar = sug.crear, sug.cambiar

# Lo que muestra la pantalla, leido de la pantalla misma y no de las variables.
PANTALLA = """() => ({
    nivel: document.getElementById('panel-verif').dataset.nivel,
    titulo: document.getElementById('pv-nivel').textContent,
    total: Number(document.getElementById('pv-total').textContent),
    verificados: Number(document.getElementById('pv-verificados').textContent),
    mensaje: document.getElementById('pv-mensaje').textContent,
    vivo: document.getElementById('pv-vivo').textContent,
    relleno: parseFloat(document.getElementById('pv-relleno').style.width) || 0,
    rayita: parseFloat(document.querySelector('#mini-verif span').style.width) || 0,
    abierta: document.getElementById('panel-verif').classList.contains('visible'),
})"""

PCT = "() => document.getElementById('pv-pct').textContent"

# Contraste de un texto contra lo que tiene detras (WCAG). Mirar el color no basta.
CONTRASTE = """(sel) => {
    const lum = (c) => {
        const [r, g, b] = c.match(/\\d+(\\.\\d+)?/g).slice(0, 3).map((v) => {
            v = Number(v) / 255;
            return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const fondoDe = (e) => {
        for (; e; e = e.parentElement) {
            const b = getComputedStyle(e).backgroundColor;
            if (b !== 'rgba(0, 0, 0, 0)' && b !== 'transparent') return b;
        }
        return 'rgb(255, 255, 255)';
    };
    const e = document.querySelector(sel);
    const [x, y] = [lum(getComputedStyle(e).color), lum(fondoDe(e))].sort((p, q) => q - p);
    return Math.round((x + 0.05) / (y + 0.05) * 100) / 100;
}"""


def llega(page, js, arg=None):
    """Espera lo que debe llegar SOLO. Si no llega en 5 s, no llego."""
    try:
        page.wait_for_function(js, arg=arg, timeout=5000)
        return True
    except PWTimeout:
        return False


def cuenta(page, verificados, total):
    return llega(page, """([v, t]) => {
        const n = (id) => Number(document.getElementById(id).textContent);
        return n('pv-verificados') === v && n('pv-total') === t; }""", [verificados, total])


def main():
    capturas = sys.argv[1] if len(sys.argv) > 1 else None
    print("Porcentaje de verificacion - copia de trabajo")
    if capturas:
        os.makedirs(capturas, exist_ok=True)

    def foto(page, nombre):
        if capturas:
            page.wait_for_timeout(700)      # que la barra termine de llenarse
            page.screenshot(path=os.path.join(capturas, nombre + ".png"))

    tmp = tempfile.mkdtemp(prefix="verif_porcentaje_")
    perfil = os.path.join(tmp, "perfil")
    try:
        base.preparar(tmp, None)
        srv = base.Servidor(tmp)
        url = f"http://127.0.0.1:{srv.puerto}/Verificador/index.html"
        with sync_playwright() as pw:
            # Con red una vez, para que el telefono guarde la app y sus librerias.
            ctx = base.abrir_chrome(pw, perfil)
            page = ctx.new_page()
            page.goto(url)
            page.evaluate("""() => Promise.race([
                navigator.serviceWorker ? navigator.serviceWorker.ready : null,
                new Promise((r) => setTimeout(r, 15000))])""")
            page.wait_for_timeout(1500)
            ctx.close()

            srv.apagar()
            ctx = base.abrir_chrome(pw, perfil)
            ctx.set_offline(True)
            page = ctx.new_page()
            page.set_viewport_size(TELEFONO)
            errores = []
            base.vigilar(page, errores)
            page.goto(url, timeout=15000)
            base.simular_sesion(page)
            page.wait_for_function("() => typeof persistenciaLocal !== 'undefined' && persistenciaLocal",
                                   timeout=10000)
            page.evaluate("() => { const s = document.getElementById('splash-screen'); if (s) s.style.display = 'none'; }")
            page.evaluate(sug.ESPIA)
            page.evaluate(sug.ENTRAR)

            otro = ctx.new_page()
            otro.goto(url, timeout=15000)
            otro.wait_for_function("() => typeof persistenciaLocal !== 'undefined' && persistenciaLocal",
                                   timeout=10000)
            # La pestana que se mira va adelante. Chrome no avanza las transiciones de una
            # pestana de atras: el color del nivel se quedaba pegado en el anterior y el
            # contraste se media sobre un color que en el telefono nunca se ve.
            page.bring_to_front()

            # 1. LOS NUMEROS: los mismos casos que la prueba de la barra de la caja.
            casos = [(0, 35, 0), (4, 35, 11), (35, 35, 100), (1, 3, 33), (2, 3, 66),
                     (199, 200, 99), (0, 0, 0), (5, 0, 0), (40, 35, 100), (-1, 10, 0)]
            malos = [c for c in casos if page.evaluate("([v, t]) => porcentajeVerif(v, t)", c[:2]) != c[2]]
            anota("el porcentaje va hacia abajo y solo dice 100 con todos (como la caja)", not malos, str(malos))
            niveles = [(0, 0, "vacio"), (0, 10, "baja"), (39, 100, "baja"), (40, 100, "media"),
                       (79, 100, "media"), (80, 100, "alta"), (199, 200, "alta"), (35, 35, "completa")]
            malos = [n for n in niveles if page.evaluate(
                "([v, t]) => nivelVerif(porcentajeVerif(v, t), t)", n[:2]) != n[2]]
            anota("baja bajo 40, media hasta 79, alta hasta 99, completa en 100", not malos, str(malos))

            # 2. EL TITULO ABRE LA PANTALLA, y la rayita no le quita alto a la principal.
            hueco = page.evaluate("""() => {
                const t = document.querySelector('.brand-title').getBoundingClientRect();
                const s = document.querySelector('.status').getBoundingClientRect();
                return Math.round(s.top - t.bottom); }""")
            anota("la rayita sale del margen que ya tenia el titulo: nada baja", hueco == 14, f"{hueco} px")
            antes = sug.cuantos_oyentes(page)
            page.click(".brand-title")
            p = page.evaluate(PANTALLA)
            anota("tocar VIVE QUINTAY abre la pantalla de verificacion", p["abierta"])
            anota("con el parking vacio: PARKING VACIO y sin porcentaje",
                  p["nivel"] == "vacio" and p["titulo"] == "PARKING VACÍO" and page.evaluate(PCT) == "—", str(p))
            anota("abrirla no engancha otro oyente: no cuesta lecturas",
                  sug.cuantos_oyentes(page) == antes, f"{antes} -> {sug.cuantos_oyentes(page)}")
            textos = page.evaluate("() => document.getElementById('panel-verif').innerText")
            anota("dice parking, no patio", "PATIO" not in textos.upper() and "PARKING" in textos.upper(), textos[:80])

            # 3. LA CUENTA: los mismos autos que la prueba de la caja (2 de 4).
            crear(otro, "ZZ7001", tipo="Pase Diario", status="PAGADO", pago="SI", verificado=True)
            crear(otro, "ZZ7002", tipo="Pase Diario", status="PAGADO", pago="SI", verificado=True)
            crear(otro, "ZZ7003", tipo="Pase Diario", status="PAGADO", pago="SI")
            crear(otro, "ZZ7004", tipo="Ticket por Minuto", status="Activo")
            anota("cuenta los del parking y los verificados de esos (2 de 4, como la caja)",
                  cuenta(page, 2, 4), str(page.evaluate(PANTALLA)))
            p = page.evaluate(PANTALLA)
            # El numero sube junto con la barra: se espera a que llegue, no se lee a medio camino.
            anota("50 %: nivel medio, con su titulo y lo que falta",
                  llega(page, f"() => ({PCT})() === '50%'") and p["nivel"] == "media"
                  and p["titulo"] == "VERIFICACIÓN MEDIA" and p["mensaje"].startswith("Faltan 2 autos"), str(p))
            anota("la barra y la rayita miden lo mismo", p["relleno"] == 50 and p["rayita"] == 50, str(p))
            foto(page, "1_media")

            # 4. LO QUE NO CUENTA.
            crear(otro, "ZZ7005", tipo="Pase Diario", status="PAGADO", pago="SI", salida_terreno="12:40")
            crear(otro, "ZZ7006", tipo="Pase Diario", status="PAGADO", pago="SI", verificado=True,
                  salida_terreno="12:50")
            page.wait_for_timeout(800)
            anota("el pase que ya salio no cuenta, ni verificado", cuenta(page, 2, 4), str(page.evaluate(PANTALLA)))
            crear(otro, "ZZ7007", tipo="Ticket por Minuto", status="Finalizado", verificado=True)
            page.wait_for_timeout(800)
            anota("un ticket FINALIZADO (se fue) no cuenta", cuenta(page, 2, 4))
            crear(otro, "ZZ7008", tipo="Pase Diario", status="PAGADO", pago="SI", verificado="otra")
            anota("verificado en OTRA estadia: cuenta como auto, no como verificado", cuenta(page, 2, 5))
            ayer = page.evaluate("""() => { const d = new Date(Date.now() - 86400000);
                return String(d.getDate()).padStart(2, '0') + '-' +
                       String(d.getMonth() + 1).padStart(2, '0') + '-' + d.getFullYear(); }""")
            crear(otro, "ZZ7009", tipo="Pase Diario", status="PAGADO", pago="SI", fecha=ayer)
            anota("un auto de otro dia que sigue adentro cuenta (como en la caja)", cuenta(page, 2, 6))
            anota("2 de 6 es 33 %, no 34: va hacia abajo", llega(page, f"() => ({PCT})() === '33%'"),
                  page.evaluate(PCT))
            p = page.evaluate(PANTALLA)
            anota("33 %: nivel bajo", p["nivel"] == "baja" and p["titulo"] == "VERIFICACIÓN BAJA", str(p))
            foto(page, "2_baja")

            # 5. EN VIVO: con la pantalla abierta todo llega solo.
            for patente in ("ZZ7003", "ZZ7004", "ZZ7008", "ZZ7009"):
                cambiar(otro, patente, verificacion={"por": "Pedro", "hora": "11:30", "obs": "",
                                                    "ingreso": otro.evaluate(
                    "(p) => db.collection('activos').doc(p).get({ source: 'cache' })"
                    ".then((d) => estadiaDe(d.data()))", patente)})
                if patente == "ZZ7004":
                    anota("otro operador verifica: sube solo, sin tocar nada", cuenta(page, 4, 6))
            anota("con todos verificados: VERIFICACION COMPLETA y 100 %",
                  cuenta(page, 6, 6) and llega(page, f"() => ({PCT})() === '100%'")
                  and page.evaluate(PANTALLA)["nivel"] == "completa", str(page.evaluate(PANTALLA)))
            foto(page, "3_completa")
            crear(otro, "ZZ7010", tipo="Ticket por Minuto", status="Activo")
            anota("entra un auto: deja de estar completa", cuenta(page, 6, 7)
                  and page.evaluate(PANTALLA)["nivel"] == "alta", str(page.evaluate(PANTALLA)))
            anota("6 de 7 es 85 %, alta", llega(page, f"() => ({PCT})() === '85%'"), page.evaluate(PCT))
            cambiar(otro, "ZZ7010", status="Finalizado")
            anota("se paga y se va: vuelve a completa", cuenta(page, 6, 6))
            cambiar(otro, "ZZ7009", salida_terreno="15:00")
            anota("un pase sale por terreno: deja de contar", cuenta(page, 5, 5))
            cambiar(otro, "ZZ7009", salida_terreno=None)
            anota("y si vuelve a entrar, cuenta de nuevo", cuenta(page, 6, 6))

            # 6. SIN SENAL lo dice, en vez de hacerse pasar por en vivo.
            anota("sin senal la pantalla dice SIN SENAL", page.evaluate(PANTALLA)["vivo"] == "SIN SEÑAL",
                  page.evaluate(PANTALLA)["vivo"])

            # 7. Se lee de noche y a pleno sol.
            bajos = []
            for nivel, (v, t) in (("baja", (1, 10)), ("media", (5, 10)), ("alta", (9, 10)), ("completa", (10, 10))):
                for sol in (False, True):
                    page.evaluate("(s) => { if (document.body.classList.contains('modo-sol') !== s) toggleModoSol(); }", sol)
                    page.evaluate("([v, t]) => pintarVerificacion(v, t, false)", [v, t])
                    page.wait_for_timeout(450)      # los colores cambian con transicion
                    for sel, minimo in (("#pv-nivel", 3.0), ("#pv-mensaje", 4.5), ("#pv-pct", 4.5),
                                        (".pv-cifra .r", 4.5), (".pv-cifra.verif .n", 3.0),
                                        (".pv-escala span:not(.actual)", 3.0)):
                        r = page.evaluate(CONTRASTE, sel)
                        if r < minimo:
                            bajos.append(f"{nivel}{' sol' if sol else ''} {sel}: {r}")
            anota("todo se lee, de noche y en modo sol (WCAG)", not bajos, "; ".join(bajos))
            page.evaluate("() => { if (document.body.classList.contains('modo-sol')) toggleModoSol(); }")

            # 8. SE CIERRA COMO EL PANEL DEL RESULTADO: con SALIR y con el gesto de volver.
            page.click("#btn-salir-verif")
            anota("SALIR la cierra", llega(page, "() => !document.getElementById('panel-verif').classList.contains('visible')"))
            page.click(".brand-title")
            page.go_back()
            anota("el gesto de volver la cierra, sin salirse de la app",
                  llega(page, "() => !document.getElementById('panel-verif').classList.contains('visible')")
                  and page.url.endswith("index.html"), page.url)

            # 9. En un telefono chico y bajo, SALIR queda a la vista.
            page.set_viewport_size({"width": 360, "height": 640})
            page.click(".brand-title")
            page.wait_for_timeout(300)
            anota("telefono de 360 x 640: SALIR a la vista y el rotulo no topa con EN VIVO", page.evaluate("""() => {
                const b = document.getElementById('btn-salir-verif').getBoundingClientRect();
                const r = document.querySelector('.pv-rotulo').getBoundingClientRect();
                const v = document.getElementById('pv-vivo').getBoundingClientRect();
                return b.bottom <= innerHeight && r.right < v.left; }"""))
            page.click("#btn-salir-verif")

            # 10. Al cerrar sesion queda en cero: el siguiente operador no ve numeros viejos.
            page.evaluate("() => alCambiarSesion(null)")
            page.wait_for_timeout(300)
            p = page.evaluate(PANTALLA)
            anota("al cerrar sesion vuelve a PARKING VACIO", p["nivel"] == "vacio" and p["rayita"] == 0, str(p))

            anota("sin errores de JavaScript ni avisos", not errores, "; ".join(errores)[:200])
            ctx.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = sum(base.resultados)
    print(f"\n{ok} de {len(base.resultados)} bien")
    sys.exit(0 if ok == len(base.resultados) else 1)


if __name__ == "__main__":
    main()
