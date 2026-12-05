"""El COBRO POR MINUTO desde la PWA (solo administrador), de punta a punta, en un Chrome sin
ventana y SIN tocar la nube.

Pedido suyo (04-12-2026): *"Necesito una opcion para cobrar por minuto, pero solo disponible
para la PWA VERIFICADOR version ADMIN"*. Decidido con el: efectivo y tarjeta, el boton al
verificar y en SALIDA, sin imprimir, y las tarifas en un apartado de configuracion del
Panel Admin (`config/cobro_minuto`).

QUE SE PRUEBA:
  1. La cuenta es la de la caja: una tabla sacada de vqspa_core.cobro_minuto_core,
     minutos_cobrables y hora_de_terreno (04-12-2026) contra las funciones de la pagina.
  2. Un OPERADOR no ve nada de esto: ni el boton, ni la configuracion, ni en SALIDA.
  3. El ADMINISTRADOR sin tarifas: la ventana lo dice y lleva a configurarlas.
  4. La configuracion: valida los numeros, guarda, y el permiso negado se dice claro.
  5. Cobrar: el monto, el metodo obligatorio, lo que queda escrito en el auto (los campos de
     la caja + `cobro_terreno`) y la tarjeta PAGADO despues.
  6. Lo que NO tiene que cobrar: sin senal, ya cobrado (por la caja mientras tanto), otra
     estadia, servidor que no contesta (no se sabe si quedo: no dice "no se cobro").
  7. Cliente frecuente: tope del pase diario.
  8. SALIDA: PAGA EN CAJA + COBRAR AQUI, y la ventana queda encima del modal.
  9. (04-12-2026, pedido suyo) *"Al seleccionar efectivo debe aparecer una calculadora de
     efectivo, [...] redondeado igual como el software. Tanto en tiempo como en plata"*: la
     calculadora de la caja (PAGA CON, billetes, VUELTO/FALTAN), solo pesos enteros y en
     multiplos de $10, el tiempo escrito como la caja y el monto congelado al abrir.

COMO SE SIMULA EL SERVIDOR. Todo corre con la red cortada, como `probar_verificacion.py`.
El cobro es una transaccion, y una transaccion necesita al servidor: se reemplaza
`db.runTransaction` por una que lee lo guardado en el telefono y escribe ahi mismo. Lo que
se prueba es la LOGICA del cobro (que lee, que decide, que escribe), no Firestore.

    <python con playwright> probar_cobro.py [carpeta para las capturas]
"""
import os
import shutil
import sys
import tempfile

import probar_sin_senal as base
from playwright.sync_api import sync_playwright

TELEFONO = {"width": 412, "height": 915}
CAPTURAS = sys.argv[1] if len(sys.argv) > 1 else None
anota = base.anota

# (minutos, tarifa, tope, tope_frecuente, es_frecuente, lo que cobra la caja)
# Sacado de vqspa_core.cobro_minuto_core el 04-12-2026. Ojo con los bordes del redondeo:
# 1 min = $35 -> $30 (la unidad 5 baja) y 43 min = $1.505 -> $1.500.
TABLA_CAJA = [
    (1, 35, 8500, 4000, False, 30), (2, 35, 8500, 4000, False, 70),
    (42, 35, 8500, 4000, False, 1470), (43, 35, 8500, 4000, False, 1500),
    (115, 35, 8500, 4000, True, 4000), (114, 35, 8500, 4000, True, 3990),
    (242, 35, 8500, 4000, False, 8470), (243, 35, 8500, 4000, False, 8500),
    (600, 35, 8500, 4000, False, 8500), (7, 33, 8500, 4000, False, 230),
    (9, 37, 8500, 4000, False, 330), (13, 37, 8500, 4000, False, 480),
    (17, 41, 700, 500, False, 700), (17, 41, 700, 500, True, 500),
]
# segundos dentro -> minutos que cobra la caja (minutos_cobrables)
MINUTOS_CAJA = [(0, 1), (59, 1), (60, 1), (119, 1), (120, 2), (3599, 59), (3600, 60)]
# hora del telefono -> hora que entiende la caja (hora_de_terreno)
# minutos -> como lo escribe la caja en su ventana de pago (preguntar_metodo_pago)
TIEMPO_CAJA = [(1, "1 MIN"), (42, "42 MIN"), (59, "59 MIN"), (60, "1 HORA 0 MIN"),
               (65, "1 HORA 5 MIN"), (150, "2 HORAS 30 MIN"), (600, "10 HORAS 0 MIN")]
HORAS_CAJA = [("8:41:42 p. m.", "20:41:42"), ("12:05:00 a. m.", "00:05:00"),
              ("12:05:00 p. m.", "12:05:00"), ("09:15:30", "09:15:30")]


def foto(page, nombre):
    if CAPTURAS:
        page.wait_for_function("""() => [...document.querySelectorAll('[id^="flash-"]')]
            .every((f) => getComputedStyle(f).display === 'none')""", timeout=5000)
        page.screenshot(path=os.path.join(CAPTURAS, nombre + ".png"))


def como(page, nombre, rol):
    page.evaluate("""([n, r]) => {
        usuarioActual = n; rolActual = r;
        document.body.classList.toggle('es-admin', r === 'administrador');
    }""", [nombre, rol])


def en_linea(page, si):
    """El cobro mira `navigator.onLine`; la red de la prueba sigue cortada igual."""
    page.evaluate("(s) => { window.__enLinea = s; }", si)


def ticket(page, patente, minutos, **campos):
    """Un ticket por minuto que entro hace `minutos` (y 10 s), como lo deja la caja."""
    page.evaluate("""([p, m, extra]) => {
        const d = new Date(Date.now() - (m * 60 + 10) * 1000);
        const fecha = String(d.getDate()).padStart(2, '0') + '-' +
                      String(d.getMonth() + 1).padStart(2, '0') + '-' + d.getFullYear();
        const hora = d.toLocaleTimeString('es-CL', { hourCycle: 'h23' });
        db.collection('activos').doc(p).set(Object.assign(
            { patente: p, tipo: 'Ticket por Minuto', status: 'Activo', fecha, hora }, extra));
    }""", [patente, minutos, campos])


def leer(page, patente):
    return page.evaluate("""(p) => db.collection('activos').doc(p).get({ source: 'cache' })
        .then((s) => s.exists ? s.data() : null)""", patente)


def consultar(page, patente):
    page.evaluate("() => { cerrarCobro(); cerrarObservaciones(); cerrarPanelResultado(); }")
    page.wait_for_timeout(150)
    page.fill("#inputPatente", patente)
    base.con_plazo(page, "verificarPatente", 20)
    page.wait_for_timeout(150)


def hay(page, selector):
    return page.evaluate("(s) => !!document.querySelector(s) && "
                         "document.querySelector(s).offsetParent !== null", selector)


def texto(page, selector):
    return page.evaluate("(s) => { const e = document.querySelector(s); "
                         "return e ? e.innerText.replace(/\\s+/g, ' ').trim() : ''; }", selector)


def ventana_abierta(page):
    return page.evaluate("() => getComputedStyle(document.getElementById('cobro-modal')).display") == "flex"


def abrir_cobro_desde_tarjeta(page, donde="#display-resultado"):
    base.con_plazo(page, f"""async () => {{
        document.querySelector('{donde} .btn-cobrar').click();
        for (let i = 0; i < 100; i++) {{
            const e = document.getElementById('cobro-error').textContent;
            if (cobroActual && (cobroActual.listo || (e && e !== 'Calculando…'))) return true;
            await new Promise((r) => setTimeout(r, 50));
        }}
    }}""", 10)
    page.wait_for_timeout(100)


def efectivo(page, billete=5000):
    """EFECTIVO y, en la calculadora, el billete con que paga."""
    page.click(".cobro-metodo[data-metodo='Efectivo']")
    page.evaluate("(b) => pagaConBillete(b)", billete)


def confirmar(page, segundos=20):
    r, _ = base.con_plazo(page, "confirmarCobro", segundos)
    page.wait_for_timeout(300)
    return r


def main():
    if CAPTURAS:
        os.makedirs(CAPTURAS, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="verif_cobro_")
    perfil = os.path.join(tmp, "perfil")
    try:
        base.preparar(tmp, None)
        srv = base.Servidor(tmp)
        url = f"http://127.0.0.1:{srv.puerto}/Verificador/index.html"
        with sync_playwright() as pw:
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
            # navigator.onLine lo decide la prueba (ver en_linea); arranca sin senal.
            ctx.add_init_script("""
                window.__enLinea = false;
                Object.defineProperty(Navigator.prototype, 'onLine',
                    { get: () => window.__enLinea, configurable: true });""")
            page = ctx.new_page()
            page.set_viewport_size(TELEFONO)
            errores = []
            base.vigilar(page, errores)
            page.goto(url, timeout=15000)
            base.simular_sesion(page)
            page.wait_for_function("() => typeof persistenciaLocal !== 'undefined' && persistenciaLocal",
                                   timeout=10000)
            page.evaluate("() => { const s = document.getElementById('splash-screen'); if (s) s.style.display = 'none'; }")

            # EL SERVIDOR SIMULADO. `__tx`: 'ok' acepta, 'colgado' nunca contesta, 'red' falla.
            # `__cfg`: 'ok' acepta guardar la configuracion, 'negado' = regla que no deja.
            page.evaluate("""() => {
                window.__tx = 'ok'; window.__cfg = 'ok'; window.__escrituras = 0;
                const leerGuardado = async (ref) => {
                    const q = await ref.parent.where(firebase.firestore.FieldPath.documentId(), '==', ref.id)
                        .get({ source: 'cache' });
                    return q.empty ? { exists: false, data: () => undefined } : q.docs[0];
                };
                db.runTransaction = async (fn) => {
                    if (window.__tx === 'colgado') return new Promise(() => {});
                    if (window.__tx === 'red') { const e = new Error('sin red'); e.code = 'unavailable'; throw e; }
                    const escr = [];
                    const r = await fn({ get: leerGuardado, update: (ref, d) => { escr.push([ref, d]); } });
                    escr.forEach(([ref, d]) => { ref.update(d).catch(() => {}); window.__escrituras++; });
                    return r;
                };
                const P = firebase.firestore.DocumentReference.prototype, set0 = P.set;
                P.set = function (...a) {
                    if (this.path !== 'config/cobro_minuto') return set0.apply(this, a);
                    if (window.__cfg === 'negado') {
                        const e = new Error('Missing or insufficient permissions.'); e.code = 'permission-denied';
                        return Promise.reject(e);
                    }
                    set0.apply(this, a).catch(() => {});
                    return Promise.resolve();
                };
            }""")

            # ── 1. LA CUENTA ES LA DE LA CAJA ──
            malas = page.evaluate("""(tabla) => tabla.filter(([m, t, tope, tf, fr, esperado]) =>
                cobroMonto(m, { tarifa_minuto: t, tope: tope, tope_frecuente: tf }, fr) !== esperado)""",
                                  TABLA_CAJA)
            anota(f"monto igual a la caja en los {len(TABLA_CAJA)} casos de la tabla", not malas, str(malas))
            malas = page.evaluate("""(tabla) => tabla.filter(([s, esperado]) => {
                const ini = new Date(2026, 11, 4, 10, 0, 0);
                return cobroMinutos(ini, new Date(ini.getTime() + s * 1000)) !== esperado; })""",
                                  MINUTOS_CAJA)
            anota("minutos completos con minimo 1, como la caja", not malas, str(malas))
            malas = page.evaluate("""(tabla) => tabla.filter(([h, esperado]) => {
                const d = cobroInicio('04-12-2026', h);
                const t = d && [d.getHours(), d.getMinutes(), d.getSeconds()]
                    .map((n) => String(n).padStart(2, '0')).join(':');
                return t !== esperado; })""", HORAS_CAJA)
            anota("la hora del telefono (a. m./p. m.) se entiende como la entiende la caja", not malas, str(malas))
            malas = page.evaluate("""(t) => t.filter(([m, esperado]) => cobroDuracion(m) !== esperado)""",
                                  TIEMPO_CAJA)
            anota("el tiempo se escribe como en la ventana de pago de la caja", not malas, str(malas))
            anota("una configuracion rara no sirve para cobrar", page.evaluate("""() =>
                cobroConfigValida({ tarifa_minuto: 35, tope: 20, tope_frecuente: 4000 }) === null &&
                cobroConfigValida({ tarifa_minuto: 0, tope: 8500, tope_frecuente: 4000 }) === null &&
                cobroConfigValida({ tarifa_minuto: 35.5, tope: 8500, tope_frecuente: 4000 }) === null &&
                cobroConfigValida({ tarifa_minuto: '35', tope: 8500, tope_frecuente: 4000 }) !== null &&
                cobroConfigValida(null) === null"""))

            ticket(page, "ZZ7001", 42)
            ticket(page, "ZZ7002", 30)
            ticket(page, "ZZ7003", 20)
            ticket(page, "ZZ7004", 15)
            ticket(page, "ZZ7005", 200)                  # frecuente: tope del pase
            ticket(page, "ZZ7006", 10)
            ticket(page, "ZZ7007", 25)                   # para SALIDA
            ticket(page, "ZZ7008", 5)                    # servidor colgado
            page.evaluate("""() => {
                db.collection('activos').doc('ZZ7009').set({ patente: 'ZZ7009', tipo: 'Pase Diario',
                    status: 'Activo', pago: 'NO', metodo_pago: 'Pendiente', fecha: fechaDeHoy(), hora: '09:00:00' });
                db.collection('config').doc('frecuentes').set({ lista: ['ZZ7005'] });
            }""")

            # ── 2. UN OPERADOR NO VE NADA ──
            como(page, "Marcela", "operador")
            consultar(page, "ZZ7001")
            anota("operador: ticket PENDIENTE sin boton COBRAR", not hay(page, "#display-resultado .btn-cobrar")
                  and "PENDIENTE" in texto(page, "#display-resultado .result-card"))
            anota("operador: el Panel Admin (y la configuracion) no esta a la vista", not hay(page, "#btn-panel"))
            page.evaluate("() => { cerrarPanelResultado(); document.getElementById('salida-modal').classList.add('activo'); }")
            base.con_plazo(page, "() => salBuscar('ZZ7007', 'salida')", 20)
            anota("operador: en SALIDA dice PAGA EN CAJA y nada mas",
                  "PAGA EN CAJA" in texto(page, "#sal-resultado") and not hay(page, "#sal-resultado .btn-cobrar"))
            page.evaluate("() => abrirCobro('ZZ7001')")
            page.wait_for_timeout(200)
            anota("operador: llamar a abrirCobro a mano no abre nada", not ventana_abierta(page))
            page.evaluate("() => { document.getElementById('salida-modal').classList.remove('activo'); "
                          "document.getElementById('sal-resultado').innerHTML = ''; }")

            # ── 3. ADMINISTRADOR SIN TARIFAS ──
            como(page, "Micka", "administrador")
            consultar(page, "ZZ7001")
            anota("admin: el boton COBRAR AQUI esta bajo la tarjeta", hay(page, "#display-resultado .btn-cobrar"),
                  texto(page, "#display-resultado .btn-cobrar"))
            abrir_cobro_desde_tarjeta(page)
            anota("sin tarifas: la ventana lo dice", "Falta configurar" in texto(page, "#cobro-error"))
            anota("y ofrece CONFIGURAR TARIFAS, sin monto ni boton de cobrar",
                  hay(page, "#cobro-configurar") and not hay(page, "#cobro-confirmar"))
            foto(page, "1 sin tarifas")
            page.click("#cobro-configurar")
            page.wait_for_timeout(800)
            anota("CONFIGURAR abre el Panel Admin", page.evaluate(
                "() => document.getElementById('panel-modal').classList.contains('activo')") and not ventana_abierta(page))
            anota("y el apartado dice que falta configurar", "Sin configurar" in texto(page, "#cfg-cobro-msg"))

            # ── 4. LA CONFIGURACION ──
            page.fill("#cfg-tarifa", "35")
            page.fill("#cfg-tope", "20")
            page.fill("#cfg-tope-frec", "4000")
            page.click("#cfg-cobro-guardar")
            page.wait_for_timeout(300)
            anota("tope menor que la tarifa: no guarda y lo dice", "Revisa los números" in texto(page, "#cfg-cobro-msg")
                  and page.evaluate("() => cobroConfig") is None)
            page.fill("#cfg-tope", "8500")
            page.click("#cfg-cobro-guardar")
            page.wait_for_timeout(300)
            anota("sin senal no guarda (no queda en cola)", "Sin señal" in texto(page, "#cfg-cobro-msg"))
            en_linea(page, True)
            page.evaluate("() => { window.__cfg = 'negado'; }")
            page.click("#cfg-cobro-guardar")
            page.wait_for_timeout(500)
            anota("regla de Firestore que no deja: se dice cual falta",
                  "config/cobro_minuto" in texto(page, "#cfg-cobro-msg"), texto(page, "#cfg-cobro-msg"))
            page.evaluate("() => { window.__cfg = 'ok'; }")
            page.click("#cfg-cobro-guardar")
            page.wait_for_timeout(500)
            en_linea(page, False)
            anota("guardada: lo dice con los tres montos",
                  "Guardado" in texto(page, "#cfg-cobro-msg") and "$8.500" in texto(page, "#cfg-cobro-msg"),
                  texto(page, "#cfg-cobro-msg"))
            cfg = page.evaluate("() => db.collection('config').doc('cobro_minuto').get({source:'cache'}).then((s) => s.data())")
            anota("en config/cobro_minuto: numeros, quien y cuando",
                  cfg.get("tarifa_minuto") == 35 and cfg.get("tope") == 8500 and cfg.get("tope_frecuente") == 4000
                  and cfg.get("por") == "Micka" and cfg.get("uid") == "prueba-sin-senal" and cfg.get("fecha"), str(cfg))
            page.evaluate("() => document.getElementById('cobro-config').scrollIntoView()")
            foto(page, "2 configuracion")
            page.evaluate("() => pintarConfigCobro()")
            page.wait_for_timeout(300)
            anota("al volver a abrir el panel, la vigente con quien la guardo",
                  "Vigente" in texto(page, "#cfg-cobro-msg") and "Micka" in texto(page, "#cfg-cobro-msg")
                  and page.input_value("#cfg-tarifa") == "35")
            page.evaluate("() => cerrarPanel()")

            # ── 5. COBRAR ──
            consultar(page, "ZZ7001")
            boton = texto(page, "#display-resultado .btn-cobrar")
            anota("el boton muestra minutos y monto", "42 MIN" in boton and "$1.470" in boton, boton)
            foto(page, "3 tarjeta con cobrar")
            abrir_cobro_desde_tarjeta(page)
            anota("la ventana: patente, tiempo, tarifa y total",
                  texto(page, "#cobro-patente") == "ZZ7001" and texto(page, "#cobro-tiempo") == "42 MIN"
                  and texto(page, "#cobro-tarifa") == "$35 / min" and texto(page, "#cobro-total") == "$1.470",
                  f"{texto(page, '#cobro-tiempo')} / {texto(page, '#cobro-total')}")
            anota("sin metodo elegido no se puede confirmar", page.evaluate(
                "() => document.getElementById('cobro-confirmar').disabled") and
                "ELIGE" in texto(page, "#cobro-confirmar"))
            foto(page, "4 ventana de cobro")

            # El monto se congela al abrir, como en la caja: no se mueve aunque pase el tiempo.
            page.evaluate("() => { cobroActual.ini = new Date(cobroActual.ini.getTime() - 10 * 60000); pintarCobro(); }")
            page.wait_for_timeout(5500)
            anota("el monto queda fijo mientras la ventana esta abierta (como la caja)",
                  texto(page, "#cobro-total") == "$1.470" and texto(page, "#cobro-tiempo") == "42 MIN")
            page.evaluate("() => { cobroActual.ini = new Date(cobroActual.ini.getTime() + 10 * 60000); }")

            # LA CALCULADORA DE EFECTIVO
            anota("sin elegir medio no hay calculadora", not hay(page, "#cobro-efectivo"))
            page.click(".cobro-metodo[data-metodo='Efectivo']")
            anota("EFECTIVO abre la calculadora: PAGA CON, cinco billetes y VUELTO",
                  hay(page, "#cobro-paga") and page.evaluate("() => document.querySelectorAll('.cobro-billetes button').length") == 5
                  and texto(page, "#cobro-vuelto") == "VUELTO: $0")
            anota("sin monto recibido no se puede cobrar en efectivo",
                  page.evaluate("() => document.getElementById('cobro-confirmar').disabled")
                  and texto(page, "#cobro-confirmar") == "INGRESA CON CUÁNTO PAGA", texto(page, "#cobro-confirmar"))
            page.click(".cobro-billetes button[data-billete='1000']")
            anota("con $1.000: FALTAN $470 y no se puede cobrar",
                  texto(page, "#cobro-vuelto") == "FALTAN $470" and page.input_value("#cobro-paga") == "1.000"
                  and page.evaluate("() => document.getElementById('cobro-confirmar').disabled"),
                  texto(page, "#cobro-vuelto"))
            page.fill("#cobro-paga", "")
            page.type("#cobro-paga", "2354,7")
            anota("'2354,7' se lee como pesos enteros: queda 23.547, nunca un decimal",
                  page.input_value("#cobro-paga") == "23.547" and page.evaluate("() => cobroActual.paga") == 23547,
                  page.input_value("#cobro-paga"))
            anota("y como no es multiplo de $10 no da vuelto: no se puede cobrar",
                  "NO HAY MONEDAS" in texto(page, "#cobro-vuelto")
                  and page.evaluate("() => document.getElementById('cobro-confirmar').disabled"), texto(page, "#cobro-vuelto"))
            page.fill("#cobro-paga", "")
            page.type("#cobro-paga", "1470")
            anota("el monto justo: VUELTO $0 y se puede cobrar",
                  texto(page, "#cobro-vuelto") == "VUELTO: $0" and page.input_value("#cobro-paga") == "1.470"
                  and not page.evaluate("() => document.getElementById('cobro-confirmar').disabled"))
            page.click(".cobro-billetes button[data-billete='5000']")
            anota("tocar un billete reemplaza lo escrito (como en la caja): VUELTO $3.530",
                  texto(page, "#cobro-vuelto") == "VUELTO: $3.530" and page.input_value("#cobro-paga") == "5.000")
            anota("el billete elegido queda marcado", page.evaluate(
                "() => [...document.querySelectorAll('.cobro-billetes button.elegido')].map((b) => b.dataset.billete)") == ["5000"])
            anota("con monto que alcanza: el boton dice cuanto y como",
                  texto(page, "#cobro-confirmar") == "COBRAR $1.470 · EFECTIVO", texto(page, "#cobro-confirmar"))
            vueltos = page.evaluate("""() => { const r = []; for (const paga of [1470, 1480, 2000, 10000, 20000]) {
                cobroActual.paga = paga; r.push(cobroVuelto(cobroActual).vuelto); } cobroActual.paga = 5000; return r; }""")
            anota("todo vuelto es un entero en multiplos de $10", vueltos == [0, 10, 530, 8530, 18530]
                  and all(isinstance(v, int) and v % 10 == 0 for v in vueltos), str(vueltos))
            foto(page, "5 calculadora de efectivo")
            page.click(".cobro-metodo[data-metodo='Tarjeta']")
            anota("TARJETA esconde la calculadora", not hay(page, "#cobro-efectivo")
                  and texto(page, "#cobro-confirmar") == "COBRAR $1.470 · TARJETA")
            efectivo(page, 5000)
            anota("volver a EFECTIVO la abre vacia y se elige de nuevo",
                  texto(page, "#cobro-vuelto") == "VUELTO: $3.530")

            confirmar(page)
            anota("sin senal NO cobra y lo dice", "Sin señal" in texto(page, "#cobro-error")
                  and leer(page, "ZZ7001")["status"] == "Activo")
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            d = leer(page, "ZZ7001")
            ct = d.get("cobro_terreno") or {}
            anota("cobrado: queda Finalizado con los campos que deja la caja",
                  d.get("status") == "Finalizado" and d.get("total_pagado") == 1470
                  and d.get("metodo_pago") == "Efectivo" and d.get("pago") == "SI"
                  and d.get("fecha_salida") and len(d.get("hora_pago") or "") == 8, str(d))
            anota("y cobro_terreno: cuanto, como, quien, de que estadia, con cuanto pago y el vuelto",
                  ct.get("monto") == 1470 and ct.get("metodo") == "Efectivo" and ct.get("minutos") == 42
                  and ct.get("recibido") == 5000 and ct.get("vuelto") == 3530
                  and ct.get("tarifa") == 35 and ct.get("tope") == 8500 and ct.get("frecuente") is False
                  and ct.get("por") == "Micka" and ct.get("uid") == "prueba-sin-senal"
                  and ct.get("ingreso") == f"{d['fecha']} {d['hora']}"
                  and ct.get("hora") == d.get("hora_pago") and ct.get("fecha") == d.get("fecha_salida"), str(ct))
            anota("no toca la entrada del auto", d.get("tipo") == "Ticket por Minuto" and d.get("patente") == "ZZ7001")
            anota("la ventana se cierra y queda PAGADO + COBRADO AQUI + el VUELTO a entregar",
                  not ventana_abierta(page) and "PAGADO" in texto(page, "#display-resultado .result-card")
                  and "COBRADO AQUÍ · $1.470 · EFECTIVO" in texto(page, "#display-resultado .result-card")
                  and "VUELTO $3.530" in texto(page, "#display-resultado .result-card"),
                  texto(page, "#display-resultado .result-card"))
            foto(page, "6 cobrado")
            consultar(page, "ZZ7001")
            anota("consultado de nuevo: PAGADO y sin boton COBRAR",
                  "PAGADO" in texto(page, "#display-resultado .result-card") and not hay(page, "#display-resultado .btn-cobrar"))
            page.evaluate("() => abrirCobro('ZZ7001')")
            page.wait_for_timeout(600)
            anota("abrir el cobro de uno pagado: YA ESTA PAGADO, sin boton de cobrar",
                  "YA ESTÁ PAGADO" in texto(page, "#cobro-error") and not hay(page, "#cobro-confirmar"))
            page.evaluate("() => cerrarCobro()")

            # Tarjeta
            consultar(page, "ZZ7002")
            abrir_cobro_desde_tarjeta(page)
            page.click(".cobro-metodo[data-metodo='Tarjeta']")
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            d = leer(page, "ZZ7002")
            anota("con TARJETA: metodo 'Tarjeta' (como lo suma la caja) y $1.050",
                  d.get("metodo_pago") == "Tarjeta" and d.get("total_pagado") == 1050
                  and d["cobro_terreno"]["metodo"] == "Tarjeta" and "recibido" not in d["cobro_terreno"],
                  f"{d.get('metodo_pago')} {d.get('total_pagado')}")

            # ── 6. LO QUE NO TIENE QUE COBRAR ──
            # La caja lo cobra mientras la ventana esta abierta.
            consultar(page, "ZZ7003")
            abrir_cobro_desde_tarjeta(page)
            efectivo(page)
            # Sin `return`: sin red la promesa de update() no se cumple nunca y la prueba esperaria.
            page.evaluate("""() => { db.collection('activos').doc('ZZ7003').update({ status: 'Finalizado',
                hora_pago: '12:34:56', total_pagado: 700, metodo_pago: 'Tarjeta' }); }""")
            antes = page.evaluate("() => window.__escrituras")
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            d = leer(page, "ZZ7003")
            anota("cobrado en caja mientras tanto: YA FUE COBRADO y no se pisa",
                  "YA FUE COBRADO a las 12:34:56 · Tarjeta" in texto(page, "#cobro-error")
                  and d.get("total_pagado") == 700 and "cobro_terreno" not in d
                  and page.evaluate("() => window.__escrituras") == antes, texto(page, "#cobro-error"))
            foto(page, "7 ya cobrado en caja")
            anota("la ventana sigue abierta para leer el aviso, sin monto ni boton de cobrar",
                  ventana_abierta(page) and not hay(page, "#cobro-confirmar") and not hay(page, "#cobro-total"))
            page.evaluate("() => cerrarCobro()")

            # Salio y volvio a entrar (la caja reescribe la hora) con la ventana abierta.
            consultar(page, "ZZ7004")
            abrir_cobro_desde_tarjeta(page)
            efectivo(page)
            page.evaluate("() => { db.collection('activos').doc('ZZ7004').update({ hora: '23:59:00' }); }")
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            anota("otra estadia: no cobra, pide volver a consultar y saca el boton",
                  "volvió a entrar" in texto(page, "#cobro-error") and leer(page, "ZZ7004")["status"] == "Activo"
                  and not hay(page, "#cobro-confirmar"))
            page.evaluate("() => cerrarCobro()")

            # Falla de red al cobrar.
            consultar(page, "ZZ7006")
            abrir_cobro_desde_tarjeta(page)
            efectivo(page)
            page.evaluate("() => { window.__tx = 'red'; }")
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            anota("falla de red: no cobra, lo dice y se puede reintentar",
                  "No se cobró nada" in texto(page, "#cobro-error") and leer(page, "ZZ7006")["status"] == "Activo"
                  and not page.evaluate("() => document.getElementById('cobro-confirmar').disabled"))
            page.evaluate("() => { window.__tx = 'ok'; cerrarCobro(); }")

            # El servidor no contesta: NO se sabe si quedo.
            consultar(page, "ZZ7008")
            abrir_cobro_desde_tarjeta(page)
            efectivo(page)
            page.evaluate("() => { window.__tx = 'colgado'; }")
            en_linea(page, True)
            confirmar(page, 30)
            en_linea(page, False)
            anota("servidor sin respuesta: no dice 'no se cobro', pide consultar antes de reintentar",
                  "Puede que el cobro SÍ haya quedado" in texto(page, "#cobro-error")
                  and not hay(page, "#cobro-confirmar"), texto(page, "#cobro-error"))
            page.evaluate("() => { window.__tx = 'ok'; cerrarCobro(); }")
            anota("y la ventana se puede cerrar despues", not ventana_abierta(page))

            # ── 7. FRECUENTE ──
            consultar(page, "ZZ7005")
            boton = texto(page, "#display-resultado .btn-cobrar")
            anota("frecuente: el boton ya muestra el tope del pase ($4.000)", "$4.000" in boton, boton)
            abrir_cobro_desde_tarjeta(page)
            anota("en la ventana: $4.000 con CLIENTE FRECUENTE · TOPE",
                  texto(page, "#cobro-total") == "$4.000" and "CLIENTE FRECUENTE" in texto(page, "#cobro-nota")
                  and "TOPE $4.000" in texto(page, "#cobro-nota"), texto(page, "#cobro-nota"))
            foto(page, "8 frecuente con tope")
            page.evaluate("() => cerrarCobro()")

            # Un pase diario no se cobra por aca.
            consultar(page, "ZZ7009")
            anota("pase diario pendiente: sin boton COBRAR (va a caja, como siempre)",
                  not hay(page, "#display-resultado .btn-cobrar"))

            # ── 8. SALIDA ──
            page.evaluate("() => { cerrarPanelResultado(); document.getElementById('salida-modal').classList.add('activo'); }")
            base.con_plazo(page, "() => salBuscar('ZZ7007', 'salida')", 20)
            anota("admin en SALIDA: PAGA EN CAJA y COBRAR AQUI debajo",
                  "PAGA EN CAJA" in texto(page, "#sal-resultado") and hay(page, "#sal-resultado .btn-cobrar"))
            base.con_plazo(page, "() => salBuscar('ZZ7007', 'reingreso')", 20)
            anota("en REINGRESO no se ofrece cobrar", not hay(page, "#sal-resultado .btn-cobrar"))
            base.con_plazo(page, "() => salBuscar('ZZ7007', 'salida')", 20)
            foto(page, "9 salida con cobrar")
            abrir_cobro_desde_tarjeta(page, "#sal-resultado")
            encima = page.evaluate("""() => {
                const b = document.getElementById('cobro-total').getBoundingClientRect();
                const e = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
                return !!(e && e.closest('#cobro-modal')); }""")
            anota("la ventana de cobro queda ENCIMA del modal de SALIDA", encima)
            efectivo(page, 10000)
            en_linea(page, True)
            confirmar(page)
            en_linea(page, False)
            anota("cobrado desde SALIDA: tarjeta verde COBRADO con monto, metodo, VUELTO y tiempo",
                  "COBRADO" in texto(page, "#sal-resultado") and "$870 · EFECTIVO" in texto(page, "#sal-resultado")
                  and "VUELTO $9.130" in texto(page, "#sal-resultado") and "25 MIN" in texto(page, "#sal-resultado")
                  and leer(page, "ZZ7007")["status"] == "Finalizado", texto(page, "#sal-resultado"))
            foto(page, "10 cobrado en salida")
            page.evaluate("() => document.getElementById('salida-modal').classList.remove('activo')")

            # Modo sol: que se lea.
            page.evaluate("() => document.body.classList.add('modo-sol')")
            ticket(page, "ZZ7010", 12)
            consultar(page, "ZZ7010")
            abrir_cobro_desde_tarjeta(page)
            efectivo(page, 2000)
            colores = page.evaluate("""() => [getComputedStyle(document.querySelector('#cobro-modal .caja-cobro')).backgroundColor,
                getComputedStyle(document.getElementById('cobro-total')).color]""")
            anota("modo sol: ventana blanca y total oscuro", colores == ["rgb(255, 255, 255)", "rgb(10, 47, 79)"], str(colores))
            foto(page, "11 modo sol")
            page.evaluate("() => { cerrarCobro(); document.body.classList.remove('modo-sol'); }")

            anota("sin errores de JavaScript ni avisos", not errores, "; ".join(errores[:3]))
            ctx.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    bien = sum(1 for r in base.resultados if r)
    print(f"\n{bien} de {len(base.resultados)} bien")
    sys.exit(0 if bien == len(base.resultados) else 1)


if __name__ == "__main__":
    main()
