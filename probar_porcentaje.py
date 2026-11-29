"""El porcentaje de verificacion del parking, en su pantalla aparte.

Pedido suyo (28-11-2026): *"en el software tengo una barra que va subiendo el porcentaje
segun los operadores van verificando. Me gustaria que los operadores tambien puedan ver el
porcentaje"*. Pantalla aparte, porque en la principal no queda alto: se abre tocando VIVE
QUINTAY. Barra en porcentaje, autos totales y verificados, y color, icono y mensaje segun
si la verificacion va baja, media o alta. Al ver las capturas: *"cambiar la palabra patio
por parking"*.

EL TAG Y LA LISTA (pedido suyo del 29-11-2026): *"que la frase «Faltan X autos por revisar»
sea un tag clickeable: al presionar, el operador vera el listado de patentes pendientes de
verificacion"*. El mensaje entero es el tag, la lista sale del MISMO oyente (ni una lectura
mas) y al tocar una patente se abre su ficha, lista para verificarla ahi mismo.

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

# El tag del mensaje: null cuando no falta nadie y no hay nada que abrir.
TAG = "() => { const t = document.querySelector('#pv-mensaje .pv-tag'); return t ? t.textContent : null; }"
ABIERTA_PEND = "() => document.getElementById('panel-pend').classList.contains('visible')"
PATENTES = "() => [...document.querySelectorAll('.pp-fila')].map((f) => f.dataset.patente).join()"

# Lo que muestra cada fila de la lista, leido de la pantalla.
LISTA = """() => [...document.querySelectorAll('#pp-lista .pp-fila')].map((f) => ({
    patente: f.querySelector('.pp-patente').textContent,
    desde: f.querySelector('.pp-hora').textContent,
    punto: getComputedStyle(f.querySelector('.punto-tipo')).backgroundColor,
}))"""

# Contraste de un texto contra lo que tiene detras (WCAG). Mirar el color no basta.
CONTRASTE = """(sel) => {
    const lum = (c) => {
        const [r, g, b] = c.match(/\\d+(\\.\\d+)?/g).slice(0, 3).map((v) => {
            v = Number(v) / 255;
            return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    // El fondo puede venir en capas translucidas —el tag se pinta sobre el tono tenue del
    // nivel—, y medir contra el color a secas da un numero que nadie ve: se apilan.
    const fondoDe = (e) => {
        const capas = [];
        for (; e; e = e.parentElement) {
            const b = getComputedStyle(e).backgroundColor;
            if (b === 'rgba(0, 0, 0, 0)' || b === 'transparent') continue;
            const n = b.match(/\\d+(\\.\\d+)?/g).map(Number);
            capas.push([n[0], n[1], n[2], n.length > 3 ? n[3] : 1]);
            if (capas[capas.length - 1][3] === 1) break;
        }
        let [r, g, b] = [255, 255, 255];
        for (let i = capas.length - 1; i >= 0; i--) {
            const [cr, cg, cb, a] = capas[i];
            r = cr * a + r * (1 - a); g = cg * a + g * (1 - a); b = cb * a + b * (1 - a);
        }
        return `rgb(${r}, ${g}, ${b})`;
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
                    mirar = [("#pv-nivel", 3.0), ("#pv-mensaje", 4.5), ("#pv-pct", 4.5),
                             (".pv-cifra .r", 4.5), (".pv-cifra.verif .n", 3.0),
                             (".pv-escala span:not(.actual)", 3.0)]
                    # Con todos revisados no hay tag: no queda nada que abrir.
                    if nivel != "completa":
                        mirar += [(".pv-tag span", 4.5), (".pv-tag b", 4.5)]
                    for sel, minimo in mirar:
                        r = page.evaluate(CONTRASTE, sel)
                        if r < minimo:
                            bajos.append(f"{nivel}{' sol' if sol else ''} {sel}: {r}")
            anota("todo se lee, de noche y en modo sol (WCAG)", not bajos, "; ".join(bajos))
            page.evaluate("() => { if (document.body.classList.contains('modo-sol')) toggleModoSol(); }")

            # 8. EL MENSAJE ES UN TAG: dice CUANTOS faltan y, al tocarlo, CUALES son.
            hoy = page.evaluate("() => fechaDeHoy()")

            def revisar(patente, fecha, hora):
                """Como cuando otro operador la verifica desde su telefono."""
                cambiar(otro, patente, verificacion={"por": "Pedro", "hora": "11:30", "obs": "",
                                                     "ingreso": f"{fecha} {hora}"})

            crear(otro, "ZZ7011", tipo="Ticket por Minuto", status="Activo", hora="09:05")
            crear(otro, "ZZ7012", tipo="Pase Diario", status="PAGADO", pago="SI", hora="08:10")
            crear(otro, "ZZ7013", tipo="Pase Diario", status="PAGADO", pago="SI", hora="17:45", fecha=ayer)
            anota("tres autos sin revisar: 6 de 9", cuenta(page, 6, 9), str(page.evaluate(PANTALLA)))
            anota("el mensaje es un tag y dice cuantos faltan",
                  (page.evaluate(TAG) or "").startswith("Faltan 3 autos por revisar"), str(page.evaluate(TAG)))
            page.click("#pv-mensaje .pv-tag")
            anota("tocar el tag abre la lista, con la misma cuenta",
                  page.evaluate(ABIERTA_PEND) and page.evaluate(
                      "() => document.getElementById('pp-cuenta').textContent") == "3 autos")
            filas = page.evaluate(LISTA)
            anota("estan los que faltan y no los verificados, el mas antiguo primero",
                  [f["patente"] for f in filas] == ["ZZ7013", "ZZ7012", "ZZ7011"], str(filas))
            anota("el de ayer trae su dia; el de hoy, la hora y el tipo",
                  filas[0]["desde"] == f"Ingresó {ayer[:5]} 17:45 · Pase diario"
                  and filas[2]["desde"] == "Ingresó 09:05 · Por minuto", str(filas))
            anota("cada fila trae el punto del tipo, como las sugerencias",
                  filas[1]["punto"] == "rgb(0, 200, 83)" and filas[2]["punto"] == "rgb(255, 213, 79)", str(filas))
            foto(page, "4_lista")

            # 9. SE SALE COMO CORRESPONDE: un paso al porcentaje, SALIR al Verificador.
            page.go_back()
            anota("el gesto de volver deja el porcentaje abierto, no se sale de la app",
                  llega(page, f"() => !({ABIERTA_PEND})()") and page.evaluate(PANTALLA)["abierta"], page.url)
            page.go_back()
            anota("otro paso atras cierra tambien el porcentaje",
                  llega(page, "() => !document.getElementById('panel-verif').classList.contains('visible')")
                  and page.url.endswith("index.html"), page.url)
            page.click(".brand-title")
            page.click("#pv-mensaje .pv-tag")
            page.click("#btn-salir-pend")
            anota("SALIR desde la lista cierra las dos pantallas de una",
                  llega(page, f"() => !({ABIERTA_PEND})()"
                              " && !document.getElementById('panel-verif').classList.contains('visible')"))

            # Al tocar una patente se abre su ficha, lista para verificarla ahi mismo.
            page.click(".brand-title")
            page.click("#pv-mensaje .pv-tag")
            page.click(".pp-fila[data-patente='ZZ7011']")
            anota("tocar una patente abre su ficha",
                  llega(page, "() => document.getElementById('panel-resultado').classList.contains('visible')")
                  and page.evaluate("() => document.getElementById('inputPatente').value") == "ZZ7011"
                  and not page.evaluate(ABIERTA_PEND), base.pantalla(page)[:60])
            page.go_back()
            anota("al cerrar la ficha no reaparecen la lista ni el porcentaje: el historial queda limpio",
                  llega(page, "() => !document.getElementById('panel-resultado').classList.contains('visible')")
                  and not page.evaluate(ABIERTA_PEND) and not page.evaluate(PANTALLA)["abierta"]
                  and page.url.endswith("index.html"), page.url)

            # 10. EN VIVO: la lista sale del mismo oyente del porcentaje.
            page.click(".brand-title")
            page.click("#pv-mensaje .pv-tag")
            antes = sug.cuantos_oyentes(page)
            revisar("ZZ7012", hoy, "08:10")
            anota("otro operador verifica una: se va de la lista sola",
                  llega(page, f"() => ({PATENTES})() === 'ZZ7013,ZZ7011'"), str(page.evaluate(LISTA)))
            anota("mirar la lista no engancha otro oyente: no cuesta lecturas",
                  sug.cuantos_oyentes(page) == antes, f"{antes} -> {sug.cuantos_oyentes(page)}")
            crear(otro, "ZZ7014", tipo="Ticket por Minuto", status="Activo", hora="12:30")
            anota("entra un auto al parking: aparece solo, en el lugar que le toca",
                  llega(page, f"() => ({PATENTES})() === 'ZZ7013,ZZ7011,ZZ7014'"), str(page.evaluate(LISTA)))
            anota("el tag dice lo mismo que la lista", (page.evaluate(TAG) or "").startswith("Faltan 3 autos"),
                  str(page.evaluate(TAG)))
            for patente, fecha, hora in (("ZZ7013", ayer, "17:45"), ("ZZ7011", hoy, "09:05"),
                                         ("ZZ7014", hoy, "12:30")):
                revisar(patente, fecha, hora)
            anota("al revisar el ultimo la lista lo dice, en vez de quedarse en blanco",
                  llega(page, "() => !!document.querySelector('#pp-lista .pp-vacio')"),
                  page.evaluate("() => document.getElementById('pp-lista').innerText"))
            anota("y en el porcentaje ya no hay tag que tocar",
                  llega(page, "() => !document.querySelector('#pv-mensaje .pv-tag')") and cuenta(page, 10, 10),
                  str(page.evaluate(TAG)))
            foto(page, "5_lista_vacia")

            # 11. La lista tambien se lee de noche y a pleno sol, en los cuatro niveles.
            bajos = []
            falsa = "[{ patente: 'ZZ0001', punto: 'minuto', desde: 'Ingresó 09:05 · Por minuto' }]"
            for v, t, lista in ((1, 10, falsa), (5, 10, falsa), (9, 10, falsa), (10, 10, "[]")):
                for sol in (False, True):
                    page.evaluate("(s) => { if (document.body.classList.contains('modo-sol') !== s) toggleModoSol(); }", sol)
                    page.evaluate(f"([v, t]) => pintarVerificacion(v, t, false, {lista})", [v, t])
                    page.wait_for_timeout(450)
                    for sel, minimo in ((".pp-titulo .r", 4.5), (".pp-titulo .c", 3.0),
                                        (".pp-patente", 4.5), (".pp-hora", 4.5), (".pp-vacio p", 4.5)):
                        if not page.evaluate("(s) => !!document.querySelector(s)", sel):
                            continue
                        r = page.evaluate(CONTRASTE, sel)
                        if r < minimo:
                            bajos.append(f"{v}/{t}{' sol' if sol else ''} {sel}: {r}")
            anota("la lista se lee, de noche y en modo sol (WCAG)", not bajos, "; ".join(bajos))
            page.evaluate("() => { if (document.body.classList.contains('modo-sol')) toggleModoSol(); }")

            # En un telefono bajo y con la lista larga, SALIR sigue donde llega el pulgar.
            page.evaluate(f"""() => pintarVerificacion(0, 20, false,
                [...Array(20)].map((_, i) => ({{ patente: 'ZZ80' + String(i).padStart(2, '0'),
                    punto: 'minuto', desde: 'Ingresó 09:05 · Por minuto' }})))""")
            page.set_viewport_size({"width": 360, "height": 640})
            page.wait_for_timeout(300)
            anota("20 autos por revisar en un telefono de 360 x 640: SALIR a la vista", page.evaluate("""() => {
                const b = document.getElementById('btn-salir-pend').getBoundingClientRect();
                const l = document.getElementById('pp-lista');
                return b.bottom <= innerHeight && l.scrollHeight > l.clientHeight; }"""))
            page.set_viewport_size(TELEFONO)
            page.click("#pp-volver")
            anota("la flecha vuelve al porcentaje",
                  llega(page, f"() => !({ABIERTA_PEND})()") and page.evaluate(PANTALLA)["abierta"])

            # 12. SE CIERRA COMO EL PANEL DEL RESULTADO: con SALIR y con el gesto de volver.
            page.click("#btn-salir-verif")
            anota("SALIR la cierra", llega(page, "() => !document.getElementById('panel-verif').classList.contains('visible')"))
            page.click(".brand-title")
            page.go_back()
            anota("el gesto de volver la cierra, sin salirse de la app",
                  llega(page, "() => !document.getElementById('panel-verif').classList.contains('visible')")
                  and page.url.endswith("index.html"), page.url)

            # 13. En un telefono chico y bajo, SALIR queda a la vista.
            page.set_viewport_size({"width": 360, "height": 640})
            page.click(".brand-title")
            page.wait_for_timeout(300)
            anota("telefono de 360 x 640: SALIR a la vista y el rotulo no topa con EN VIVO", page.evaluate("""() => {
                const b = document.getElementById('btn-salir-verif').getBoundingClientRect();
                const r = document.querySelector('.pv-rotulo').getBoundingClientRect();
                const v = document.getElementById('pv-vivo').getBoundingClientRect();
                return b.bottom <= innerHeight && r.right < v.left; }"""))
            page.click("#btn-salir-verif")

            # 14. Al cerrar sesion queda en cero: el siguiente operador no ve numeros viejos.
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
