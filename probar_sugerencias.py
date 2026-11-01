"""La lista de patentes que va sugiriendo el Verificador, en vivo y con sus marcas.

Pedido suyo (31-10-2026), dos cosas:
  1. *"si entra la patente test1 y el operador NO refresca la pagina, esa patente no aparece
     como sugerencia"*. La lista era una sola lectura al abrir la pagina.
  2. Cada patente de la lista dice que es: punto verde pase diario, punto amarillo por
     minuto, y si ya se verifico, un check verde al lado.

Usa la misma maquinaria que `probar_sin_senal.py`: Chrome sin ventana, el Verificador en
localhost, Firestore y el inicio de sesion bloqueados y la sesion simulada. NADA LLEGA A LA
NUBE: los autos viven en la memoria local del telefono de prueba, que se borra al terminar.

EL OTRO TELEFONO ES UNA SEGUNDA PESTANA del mismo perfil. Firestore comparte entre pestanas
lo que escribe cada una, asi que el auto le llega a la que mira por el oyente, igual que uno
que viene de la caja, y sin que esa pestana haya hecho nada. Eso es lo que hay que probar.

    <python con playwright> probar_sugerencias.py [carpeta para las capturas]
    <python con playwright> probar_sugerencias.py --version 92c6447     (para ver que falla)

Con una carpeta, deja ahi las capturas en tamano de telefono (412 x 915).
"""
import os
import shutil
import sys
import tempfile

import probar_sin_senal as base
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

TELEFONO = {"width": 412, "height": 915}
VERDE = "rgb(0, 200, 83)"
AMARILLO = "rgb(255, 213, 79)"
CHECK = "rgb(0, 230, 118)"
anota = base.anota

# Para contar los oyentes de la coleccion y poder matar uno, como lo mataria un error de
# Firestore. Sin esto no se puede ver si un oyente se engancha dos veces o si revive.
ESPIA = """() => {
    window.__oyentes = []; window.__otros = 0; window.__soltados = 0;
    const original = firebase.firestore.Query.prototype.onSnapshot;
    firebase.firestore.Query.prototype.onSnapshot = function (...a) {
        if (this.path === 'activos') window.__oyentes.push(a.find((x, i) => i && typeof x === 'function'));
        else window.__otros++;
        const soltar = original.apply(this, a);
        return () => { window.__soltados++; soltar(); };
    };
}"""

# Como cuando el telefono se guarda en el bolsillo.
ESCONDER = """(escondida) => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => escondida });
    document.dispatchEvent(new Event('visibilitychange'));
}"""

CUENTA = """() => { const c = document.querySelector('#btn-total-pendientes .cuenta');
                  return c ? Number(c.textContent) : 0; }"""

ENTRAR = """() => alCambiarSesion({ uid: 'prueba-sugerencias', displayName: 'Marcela',
    email: 'marcela@verificador.vivequintay.cl',
    getIdTokenResult: async () => ({ claims: { rol: 'administrador' } }) })"""

FILAS = """() => {
    const lista = document.getElementById('autocomplete-list');
    if (lista.style.display !== 'block') return [];
    return [...lista.children].map((f) => {
        const p = f.querySelector('.punto-tipo'), c = f.querySelector('.marca-verif');
        return { patente: f.textContent.trim(),
                 punto: p ? getComputedStyle(p).backgroundColor : null,
                 check: c ? getComputedStyle(c).color : null };
    });
}"""


# Contraste de cada marca contra lo que tiene detras. Mirar el COLOR no basta: la primera
# version pasaba todo con un amarillo que a pleno sol no se veia (1,14 a 1). Si el punto
# lleva anillo, lo que se ve es el anillo.
CONTRASTES = """(contenedor) => {
    const lum = (c) => {
        const [r, g, b] = c.match(/\\d+/g).slice(0, 3).map((v) => {
            v = Number(v) / 255;
            return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const razon = (a, b) => {
        const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
        return Math.round((x + 0.05) / (y + 0.05) * 100) / 100;
    };
    const fondoDe = (e) => {
        for (; e; e = e.parentElement) {
            const b = getComputedStyle(e).backgroundColor;
            if (b !== 'rgba(0, 0, 0, 0)' && b !== 'transparent') return b;
        }
        return 'rgb(255, 255, 255)';
    };
    const caja = document.querySelector(contenedor);
    const medir = (s) => {
        const e = caja.querySelector(s);
        if (!e) return null;
        const c = getComputedStyle(e);
        const color = s.includes('marca') ? c.color
                    : (c.boxShadow !== 'none' ? c.boxShadow.match(/rgba?\\([^)]*\\)/)[0] : c.backgroundColor);
        return razon(color, fondoDe(e.parentElement));
    };
    return { dia: medir('.punto-tipo.dia'), minuto: medir('.punto-tipo.minuto'),
             check: medir('.marca-verif') };
}"""
MINIMO = 3.0   # WCAG 1.4.11: lo que hay que distinguir en una pantalla, sin ser texto


def se_ve(page, contenedor, nombre):
    r = page.evaluate(CONTRASTES, contenedor)
    anota(nombre, all(v is not None and v >= MINIMO for v in r.values()), str(r))


def argumentos():
    version, capturas, a = None, None, sys.argv[1:]
    if "--version" in a:
        i = a.index("--version")
        version = a[i + 1]
        del a[i:i + 2]
    if a:
        capturas = a[0]
    return version, capturas


def crear(page, patente, **campos):
    """Un auto, como lo dejaria la caja. `verificado` lo marca con la estadia que le toca."""
    doc = {"patente": patente, "fecha": "__HOY__", "hora": "10:00:00", **campos}
    page.evaluate("""(d) => {
        if (d.fecha === '__HOY__') d.fecha = fechaDeHoy();
        if (d.verificado) d.verificacion = { por: 'Pedro', hora: '11:00', obs: '',
            ingreso: d.verificado === 'otra' ? d.fecha + ' 08:00:00' : d.fecha + ' ' + d.hora };
        delete d.verificado;
        db.collection('activos').doc(d.patente).set(d);
    }""", doc)


def cambiar(page, patente, **campos):
    page.evaluate("([p, c]) => { db.collection('activos').doc(p).update(c); }", [patente, campos])


def teclear(page, texto):
    page.fill("#inputPatente", "")
    page.type("#inputPatente", texto)


def filas(page):
    return page.evaluate(FILAS)


def fila(page, patente):
    return next((f for f in filas(page) if f["patente"] == patente), None)


def llega(page, js, arg=None):
    """Espera lo que debe llegar SOLO. Si no llega en 5 s, no llego."""
    try:
        page.wait_for_function(js, arg=arg, timeout=5000)
        return True
    except PWTimeout:
        return False


def en_lista(page, patente, *marcas):
    """¿Aparece la patente en la lista abierta? `marcas` agrega condiciones sobre la fila."""
    return llega(page, """([p, m]) => [...document.querySelectorAll('#autocomplete-list > div')]
        .some((f) => f.textContent.trim() === p
                     && document.getElementById('autocomplete-list').style.display === 'block'
                     && m.every((s) => f.querySelector(s.replace('!', '')) ? !s.startsWith('!') : s.startsWith('!')))""",
                 [patente, list(marcas)])


def cuantos_oyentes(page):
    return page.evaluate("() => window.__oyentes.length")


def main():
    version, capturas = argumentos()
    print(f"Sugerencias - {'copia de trabajo' if version is None else version}")
    if capturas:
        os.makedirs(capturas, exist_ok=True)

    def foto(page, nombre):
        if capturas:
            page.wait_for_function("""() => [...document.querySelectorAll('[id^="flash-"]')]
                .every((f) => getComputedStyle(f).display === 'none')""", timeout=5000)
            page.screenshot(path=os.path.join(capturas, nombre + ".png"))

    tmp = tempfile.mkdtemp(prefix="verif_sugerencias_")
    perfil = os.path.join(tmp, "perfil")
    try:
        base.preparar(tmp, version)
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

            # Desde aca, sin red. Las dos pestanas son dos telefonos.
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
            page.evaluate(ESPIA)
            page.evaluate(ENTRAR)

            otro = ctx.new_page()
            otro.goto(url, timeout=15000)
            otro.wait_for_function("() => typeof persistenciaLocal !== 'undefined' && persistenciaLocal",
                                   timeout=10000)

            # 1. EL CASO QUE EL REPORTO. La pagina ya esta abierta y nadie la recarga.
            teclear(page, "ZZ2")
            anota("antes de entrar el auto, no hay nada que sugerir", not filas(page))
            crear(otro, "ZZ2001", tipo="Pase Diario", pago="SI", status="PAGADO", metodo_pago="Efectivo")
            page.wait_for_timeout(1500)
            teclear(page, "ZZ2")
            anota("entro por otro telefono y SIN RECARGAR ya se sugiere", en_lista(page, "ZZ2001"), str(filas(page)))

            # 2. Con la lista abierta ni siquiera hay que seguir escribiendo.
            crear(otro, "ZZ2002", tipo="Ticket por Minuto", status="Activo")
            anota("con la lista abierta, el auto nuevo aparece sin tocar nada", en_lista(page, "ZZ2002"),
                  str(filas(page)))

            # 3. Las tres situaciones.
            for patente, campos in (
                    ("ZZ2003", dict(tipo="Ticket por Minuto", status="Activo")),
                    ("ZZ2004", dict(tipo="Pase Diario", pago="SI", status="PAGADO", verificado="esta")),
                    ("ZZ2005", dict(tipo="Ticket por Minuto", status="Activo", verificado="esta")),
                    ("ZZ2006", dict(tipo="Pase Diario", pago="SI", status="PAGADO", verificado="otra")),
                    ("ZZ2007", dict(tipo="Ticket por Minuto", status="Finalizado", verificado="esta")),
                    ("ZZ2008", dict(tipo="Otra cosa", status="Activo"))):
                crear(otro, patente, **campos)
            en_lista(page, "ZZ2008")
            f = fila(page, "ZZ2001") or {}
            anota("pase diario: punto verde", f.get("punto") == VERDE, str(f))
            anota("pase diario sin verificar: sin check", f.get("check") is None, str(f))
            f = fila(page, "ZZ2002") or {}
            anota("por minuto: punto amarillo", f.get("punto") == AMARILLO, str(f))
            anota("por minuto sin verificar: sin check", f.get("check") is None, str(f))
            f = fila(page, "ZZ2004") or {}
            anota("pase diario verificado: punto verde y check verde",
                  f.get("punto") == VERDE and f.get("check") == CHECK, str(f))
            f = fila(page, "ZZ2005") or {}
            anota("por minuto verificado: punto amarillo y check verde",
                  f.get("punto") == AMARILLO and f.get("check") == CHECK, str(f))
            f = fila(page, "ZZ2006") or {}
            anota("verificado en OTRA estadia: sin check, como en la tarjeta", f and f.get("check") is None, str(f))
            f = fila(page, "ZZ2007") or {}
            anota("ticket FINALIZADO (se fue): sin check, como en la tarjeta",
                  f.get("punto") == AMARILLO and f.get("check") is None, str(f))
            f = fila(page, "ZZ2008") or {}
            anota("un tipo que no se conoce: sin punto de color, no se inventa",
                  f and f.get("punto") == "rgba(0, 0, 0, 0)" and f.get("check") is None, str(f))
            anota("el punto va antes de la patente y el check despues", page.evaluate("""() => {
                const f = [...document.querySelectorAll('#autocomplete-list > div')]
                    .find((x) => x.textContent.trim() === 'ZZ2004');
                if (!f || f.children.length !== 3) return false;
                const [a, b, c] = [...f.children].map((e) => e.getBoundingClientRect());
                return a.right <= b.left && b.right <= c.left; }"""))

            # 4. Lo que cambia en la nube se ve en la lista abierta.
            cambiar(otro, "ZZ2002", tipo="Pase Diario")
            anota("cambio de tipo: el punto cambia solo", en_lista(page, "ZZ2002", ".punto-tipo.dia"), str(fila(page, "ZZ2002")))
            otro.evaluate("""() => { const f = fechaDeHoy();
                db.collection('activos').doc('ZZ2003').update({ verificacion:
                    { por: 'Pedro', hora: '12:00', obs: '', ingreso: f + ' 10:00:00' } }); }""")
            anota("otro operador lo verifica: el check aparece solo", en_lista(page, "ZZ2003", ".marca-verif"), str(fila(page, "ZZ2003")))
            otro.evaluate("() => { db.collection('activos').doc('ZZ2006').delete(); }")
            anota("el cierre lo saca del patio: desaparece solo", llega(page, """() =>
                ![...document.querySelectorAll('#autocomplete-list > div')].some((f) => f.textContent.trim() === 'ZZ2006')"""))

            # 5. Una actualizacion no le mueve la lista al operador.
            crear(otro, "ZZ2009", tipo="Pase Diario", pago="SI", status="PAGADO")
            en_lista(page, "ZZ2009")
            page.evaluate("() => { document.getElementById('autocomplete-list').scrollTop = 60; }")
            crear(otro, "ZZ7777", tipo="Pase Diario", pago="SI", status="PAGADO")
            page.wait_for_timeout(1200)
            scroll = page.evaluate("() => document.getElementById('autocomplete-list').scrollTop")
            anota("llega un auto cualquiera y la lista no vuelve al principio", scroll == 60, str(scroll))

            # 6. Tocar la fila sigue verificando, y la verificacion propia se ve al volver.
            teclear(page, "ZZ2001")
            en_lista(page, "ZZ2001")
            page.click("#autocomplete-list > div")
            page.wait_for_selector("#display-resultado .btn-verificado", timeout=5000)
            anota("tocar la fila consulta esa patente", "PAGADO" in base.pantalla(page))
            page.click("#display-resultado .btn-verificado")
            page.wait_for_timeout(200)
            page.click("#obs-guardar")
            page.wait_for_selector("#display-resultado .tag-verificado", timeout=5000)
            page.evaluate("() => { cerrarObservaciones(); cerrarPanelResultado(); }")
            page.wait_for_timeout(200)
            teclear(page, "ZZ2001")
            anota("verificar con el boton verde deja el check en la lista",
                  en_lista(page, "ZZ2001", ".marca-verif"), str(filas(page)))

            # 7. Las parecidas: en la lista cuando no hay subcadena, y en las tarjetas.
            teclear(page, "ZZ3001")
            anota("la lista por parecido tambien lleva sus marcas",
                  en_lista(page, "ZZ2001", ".punto-tipo.dia", ".marca-verif"), str(filas(page)))
            page.evaluate("() => { document.getElementById('inputPatente').value = 'ZZ3001'; "
                          "document.getElementById('autocomplete-list').style.display = 'none'; }")
            base.con_plazo(page, "verificarPatente", 20)
            anota("las tarjetas PARECIDAS tambien", llega(page, """() => {
                const c = document.querySelector('#parecidas-box .fila-patente');
                return c && c.querySelector('.punto-tipo') && !!c.querySelector('.marca-verif'); }"""))
            crear(otro, "ZZ3002", tipo="Ticket por Minuto", status="Activo")
            anota("una parecida que entra recien aparece sola en las tarjetas", llega(page, """() =>
                [...document.querySelectorAll('#parecidas-box .fila-patente')]
                    .some((c) => c.textContent.includes('ZZ3002') && c.querySelector('.punto-tipo.minuto'))"""))
            page.click("#parecidas-box .fila-patente")
            page.wait_for_timeout(200)
            anota("tocar la tarjeta sigue pidiendo confirmacion", page.evaluate(
                "() => getComputedStyle(document.getElementById('confirma-parecida')).display") == "flex")
            page.evaluate("() => { cerrarConfirmaParecida(); cerrarPanelResultado(); }")
            page.wait_for_timeout(200)

            # 8. Lo que se escribe no puede romper la lista ni volverse HTML.
            crear(otro, "<IMG SRC=X ONERROR=ALERT(1)>", tipo="Pase Diario", status="Activo")
            page.wait_for_timeout(1000)
            teclear(page, "<IMG")
            anota("una patente rara se muestra como texto, nunca como HTML",
                  en_lista(page, "<IMG SRC=X ONERROR=ALERT(1)>")
                  and not page.evaluate("() => !!document.querySelector('#autocomplete-list img')"))
            teclear(page, "ZZ(")
            page.wait_for_timeout(100)
            anota("un parentesis en el buscador no revienta la lista", not errores, "; ".join(errores)[:160])

            # 9. Las fotos: las cuatro combinaciones, con su ejemplo.
            crear(otro, "TEST1", tipo="Pase Diario", pago="SI", status="PAGADO")
            crear(otro, "TEST2", tipo="Ticket por Minuto", status="Activo")
            crear(otro, "TEST3", tipo="Pase Diario", pago="SI", status="PAGADO", verificado="esta")
            crear(otro, "TEST4", tipo="Ticket por Minuto", status="Activo", verificado="esta")
            teclear(page, "TES")
            en_lista(page, "TEST4")
            se_ve(page, "#autocomplete-list", "se ve en la lista, modo normal")
            foto(page, "1 las tres situaciones")
            page.evaluate("() => toggleModoSol()")
            page.wait_for_timeout(200)
            se_ve(page, "#autocomplete-list", "se ve en la lista, MODO SOL")
            foto(page, "2 modo sol")

            def buscar(patente):
                page.evaluate("() => { cerrarPanelResultado(); }")
                page.wait_for_timeout(250)   # cierra con un rato: despues limpia la pantalla
                page.evaluate("""(p) => { document.getElementById('inputPatente').value = p;
                    document.getElementById('autocomplete-list').style.display = 'none'; }""", patente)
                base.con_plazo(page, "verificarPatente", 20)
                page.wait_for_timeout(300)

            buscar("TEST9")
            se_ve(page, "#parecidas-box", "se ve en las tarjetas PARECIDAS, modo sol")
            foto(page, "3 parecidas modo sol")
            buscar("TEST3ABC")
            anota("sin parecidas cercanas, las tarjetas van tenues", page.evaluate(
                "() => document.querySelectorAll('#parecidas-box .tenue').length") == 3)
            se_ve(page, "#parecidas-box", "se ve en las tarjetas tenues, modo sol")
            foto(page, "4 sin coincidencias modo sol")
            page.evaluate("() => toggleModoSol()")
            page.wait_for_timeout(200)
            se_ve(page, "#parecidas-box", "se ve en las tarjetas tenues, modo normal")
            buscar("TEST9")
            se_ve(page, "#parecidas-box", "se ve en las tarjetas PARECIDAS, modo normal")
            foto(page, "5 parecidas")
            page.evaluate("() => { cerrarPanelResultado(); }")
            page.wait_for_timeout(200)

            # 9b. PENDIENTES sale del mismo oyente: el contador no paga una escucha aparte.
            anota("hay UN solo oyente: PENDIENTES no escucha por su cuenta",
                  page.evaluate("() => window.__otros") == 0)
            n = page.evaluate(CUENTA)
            crear(otro, "ZZ4001", tipo="Ticket por Minuto", status="Activo")
            anota("entra un ticket: PENDIENTES sube solo", llega(page, f"() => ({CUENTA})() === {n + 1}"))
            cambiar(otro, "ZZ4001", status="Finalizado")
            anota("se paga: PENDIENTES baja solo", llega(page, f"() => ({CUENTA})() === {n}"))
            crear(otro, "ZZ4002", tipo="Pase Diario", status="Activo")
            page.wait_for_timeout(600)
            anota("un pase diario no cuenta como pendiente", page.evaluate(CUENTA) == n)

            # 9c. Una patente con HTML tampoco puede colarse por las tarjetas PARECIDAS, ni
            # con el mismo largo (letra por letra) ni con otro (la devuelve entera).
            crear(otro, "<B>ZZ5001", tipo="Pase Diario", status="Activo")
            page.wait_for_timeout(600)
            for buscada, caso in (("<B>ZZ5002", "mismo largo"), ("<B>ZZ50011", "otro largo")):
                buscar(buscada)
                anota(f"tarjeta PARECIDAS con HTML, {caso}: se muestra como texto", llega(
                    page, """() => [...document.querySelectorAll('#parecidas-box .fila-patente')]
                        .some((c) => c.textContent.includes('<B>ZZ5001'))""")
                    and not page.evaluate("() => !!document.querySelector('#parecidas-box b')"))
            page.evaluate("() => { cerrarPanelResultado(); }")
            page.wait_for_timeout(250)

            # 9d. La hora de un ingreso desde el telefono, siempre en 24 horas.
            page.evaluate("""() => { document.getElementById('patenteNueva').value = 'ZZ8001'; }""")
            base.con_plazo(page, "accionRegistrar", 20)
            hora = page.evaluate("""() => db.collection('activos').doc('ZZ8001').get({ source: 'cache' })
                .then((d) => d.data().hora)""")
            anota("el telefono registra la hora en 24 horas", len(hora) == 8 and hora[2] == ":" and hora[5] == ":"
                  and hora.replace(":", "").isdigit(), hora)
            page.evaluate("() => { cerrarPanelResultado(); }")
            page.wait_for_timeout(250)

            # 9e. Con la app escondida no se paga nada, y al volver se pone al dia sola.
            soltados = page.evaluate("() => window.__soltados")
            antes = cuantos_oyentes(page)
            page.evaluate(ESCONDER, True)
            anota("app escondida: deja de escuchar", page.evaluate("() => window.__soltados") == soltados + 1)
            crear(otro, "ZZ6001", tipo="Pase Diario", status="Activo")
            page.wait_for_timeout(600)
            page.evaluate(ESCONDER, False)
            anota("al volver escucha de nuevo", cuantos_oyentes(page) == antes + 1)
            page.evaluate("() => { document.getElementById('inputPatente').focus(); }")
            teclear(page, "ZZ6")
            anota("y trae lo que entro mientras estaba escondida", en_lista(page, "ZZ6001"), str(filas(page)))

            # 10. El oyente: uno solo, y nunca muerto con la sesion abierta.
            antes = cuantos_oyentes(page)
            page.evaluate(ENTRAR)
            page.wait_for_timeout(300)
            anota("volver a avisar la sesion no engancha un segundo oyente",
                  cuantos_oyentes(page) == antes, f"{antes} -> {cuantos_oyentes(page)}")
            page.evaluate("() => alCambiarSesion(null)")
            page.wait_for_timeout(300)
            page.evaluate(ENTRAR)
            anota("salir y entrar sin recargar: vuelve a escuchar", llega(page,
                  "(n) => window.__oyentes.length === n + 1", antes))
            teclear(page, "ZZ2001")
            anota("y la lista vuelve a tener los autos", en_lista(page, "ZZ2001"), str(filas(page)))
            n = page.evaluate(CUENTA)
            crear(otro, "ZZ4003", tipo="Ticket por Minuto", status="Activo")
            anota("y PENDIENTES no quedo congelado", llega(page, f"() => ({CUENTA})() === {n + 1}"))
            page.evaluate("() => { const e = window.__oyentes[window.__oyentes.length - 1]; "
                          "e({ code: 'permission-denied' }); }")
            n = cuantos_oyentes(page)
            page.wait_for_timeout(16000)
            anota("un error mata al oyente y se vuelve a enganchar solo",
                  cuantos_oyentes(page) == n + 1, f"{n} -> {cuantos_oyentes(page)}")
            page.evaluate("() => { const e = window.__oyentes[window.__oyentes.length - 1]; "
                          "e({ code: 'permission-denied' }); alCambiarSesion(null); }")
            n = cuantos_oyentes(page)
            page.wait_for_timeout(16000)
            anota("con la sesion cerrada no se vuelve a enganchar", cuantos_oyentes(page) == n,
                  f"{n} -> {cuantos_oyentes(page)}")

            anota("sin errores de JavaScript ni avisos", not errores, "; ".join(errores)[:200])
            ctx.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = sum(base.resultados)
    print(f"\n{ok} de {len(base.resultados)} bien")
    sys.exit(0 if ok == len(base.resultados) else 1)


if __name__ == "__main__":
    main()
