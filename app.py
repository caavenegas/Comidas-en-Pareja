import streamlit as st

import db

st.set_page_config(page_title="Nosotros · Restaurantes", page_icon="🍽️", layout="centered")


def _error_clave(clave1: str, clave2: str) -> str | None:
    if len(clave1) < 6:
        return "La contraseña debe tener al menos 6 caracteres."
    if clave1 != clave2:
        return "Las contraseñas no coinciden."
    return None


def revisar_enlace_recuperacion() -> None:
    """Si la app se abrió desde el enlace del correo de recuperación, lo valida."""
    params = st.query_params
    if params.get("type") != "recovery" or not params.get("token_hash"):
        return
    token_hash = params["token_hash"]
    st.query_params.clear()            # el enlace sirve una sola vez; se quita de la dirección
    if db.esta_logueado():
        db.logout()
    try:
        db.verificar_enlace_recuperacion(token_hash)
    except Exception as e:
        st.session_state["aviso_login"] = db.mensaje_error_auth(e)
    else:
        st.session_state["eligiendo_clave"] = True


def vista_nueva_clave() -> None:
    """Pantalla a la que se llega desde el enlace del correo."""
    st.title("🍽️ Nuestros restaurantes")
    st.subheader("Elige tu nueva contraseña")
    with st.form("nueva_clave"):
        clave1 = st.text_input("Nueva contraseña (mínimo 6 caracteres)", type="password")
        clave2 = st.text_input("Repite la contraseña", type="password")
        guardar = st.form_submit_button("Guardar contraseña", type="primary")
    if guardar:
        error = _error_clave(clave1, clave2)
        if error:
            st.error(error)
        else:
            try:
                db.cambiar_clave(clave1)
            except Exception as e:
                st.error(db.mensaje_error_auth(e))
            else:
                st.session_state.pop("eligiendo_clave", None)
                st.session_state["clave_cambiada"] = True
                st.rerun()
    if st.button("Cancelar"):
        db.logout()
        st.rerun()


def pestana_recuperar() -> None:
    """Pide el correo y luego el código que llega en él, junto con la contraseña nueva."""
    correo = st.session_state.get("recuperar_correo")

    if correo is None:
        st.caption("Te enviaremos un correo con un enlace y un código para elegir una contraseña nueva.")
        with st.form("recuperar"):
            email = st.text_input("Correo", key="recuperar_email")
            pedir = st.form_submit_button("Enviar correo", type="primary")
        if pedir:
            if not email.strip():
                st.error("Escribe tu correo.")
            else:
                try:
                    db.enviar_recuperacion(email.strip())
                except Exception as e:
                    st.error(db.mensaje_error_auth(e))
                else:
                    st.session_state["recuperar_correo"] = email.strip()
                    st.rerun()
        return

    st.success(
        f"Si {correo} tiene una cuenta, te llegará un correo en unos minutos. "
        "Abre el enlace o escribe aquí el código que trae."
    )
    with st.form("recuperar_codigo"):
        codigo = st.text_input("Código del correo", max_chars=10)
        clave1 = st.text_input("Nueva contraseña (mínimo 6 caracteres)", type="password",
                               key="recuperar_clave1")
        clave2 = st.text_input("Repite la contraseña", type="password", key="recuperar_clave2")
        cambiar = st.form_submit_button("Cambiar contraseña", type="primary")
    if cambiar:
        error = None if codigo.strip() else "Escribe el código que te llegó por correo."
        error = error or _error_clave(clave1, clave2)
        if error:
            st.error(error)
        else:
            try:
                # El código sirve una sola vez: si ya se validó y falló otra cosa, no se repite
                if not st.session_state.get("recuperar_verificado"):
                    db.verificar_codigo_recuperacion(correo, codigo.strip())
                    st.session_state["recuperar_verificado"] = True
                db.cambiar_clave(clave1)
            except Exception as e:
                st.error(db.mensaje_error_auth(e))
            else:
                st.session_state.pop("recuperar_correo", None)
                st.session_state.pop("recuperar_verificado", None)
                st.session_state["clave_cambiada"] = True
                st.rerun()
    if st.button("Usar otro correo o pedir uno nuevo"):
        st.session_state.pop("recuperar_correo", None)
        st.session_state.pop("recuperar_verificado", None)
        st.rerun()


def vista_login() -> None:
    st.title("🍽️ Nuestros restaurantes")
    if mensaje := st.session_state.pop("aviso_login", None):
        st.error(mensaje)
    entrar, crear, recuperar = st.tabs(["Entrar", "Crear cuenta", "Olvidé mi contraseña"])

    with entrar:
        with st.form("login"):
            email = st.text_input("Correo")
            clave = st.text_input("Contraseña", type="password")
            enviar = st.form_submit_button("Entrar", type="primary")
        if enviar:
            try:
                db.login(email.strip(), clave)
            except Exception:
                st.error("No se pudo iniciar sesión. Revisa el correo y la contraseña.")
            else:
                st.rerun()
        st.caption("¿No recuerdas tu contraseña? Ve a la pestaña «Olvidé mi contraseña».")

    with crear:
        with st.form("registro"):
            nombre = st.text_input("Tu nombre")
            email_nuevo = st.text_input("Correo", key="registro_correo")
            clave1 = st.text_input("Contraseña (mínimo 6 caracteres)", type="password",
                                   key="registro_clave1")
            clave2 = st.text_input("Repite la contraseña", type="password", key="registro_clave2")
            registrar = st.form_submit_button("Crear cuenta", type="primary")
        if registrar:
            error = _error_clave(clave1, clave2)
            if not nombre.strip() or not email_nuevo.strip():
                st.error("Escribe tu nombre y tu correo.")
            elif error:
                st.error(error)
            else:
                try:
                    con_sesion = db.registrar(email_nuevo.strip(), clave1, nombre.strip())
                except Exception as e:
                    st.error(db.mensaje_error(e))
                else:
                    if con_sesion:
                        st.rerun()
                    else:
                        st.success("Cuenta creada. Revisa tu correo para confirmarla y luego entra.")

    with recuperar:
        pestana_recuperar()


revisar_enlace_recuperacion()

if st.session_state.get("eligiendo_clave"):
    vista_nueva_clave()
    st.stop()

if not db.esta_logueado():
    vista_login()
    st.stop()

if st.session_state.pop("clave_cambiada", False):
    st.toast("✅ Contraseña actualizada")

paginas = [
    st.Page("views/inicio.py", title="Inicio", icon="🏠", default=True),
    st.Page("views/nueva.py", title="Nueva valoración", icon="➕"),
    st.Page("views/analisis_actual.py", title="Valoración actual", icon="🎯"),
    st.Page("views/analisis_acumulado.py", title="Histórico acumulado", icon="📈"),
    st.Page("views/ficha.py", title="Ficha del restaurante", icon="🔎"),
    st.Page("views/historial.py", title="Historial", icon="📒"),
    st.Page("views/restaurantes.py", title="Restaurantes", icon="📍"),
    st.Page("views/grupos.py", title="Grupos", icon="👥"),
    st.Page("views/perfil.py", title="Mi perfil", icon="👤"),
]
pagina = st.navigation(paginas)

with st.sidebar:
    import ui

    p = db.persona()
    c_foto, c_texto = st.columns([1, 3], vertical_alignment="center")
    with c_foto:
        ui.avatar(p, 40)
    c_texto.write(f"Hola, **{ui.nombre_visible(p)}**")
    if st.button("Cerrar sesión"):
        db.logout()
        st.rerun()

pagina.run()
