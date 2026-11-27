"""Acceso a Supabase: sesión, consultas y acciones. Cada sesión de Streamlit tiene su propio cliente."""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlsplit

import httpx
import streamlit as st
from supabase import create_client

# columna en la base -> etiqueta en pantalla
CRITERIOS = {
    "precio_calidad": "Precio / calidad (¿valió lo que pagamos?)",
    "sabor_presentacion": "Sabor y presentación",
    "entorno": "Entorno",
    "atencion": "Atención",
    "limpieza": "Limpieza",
}


def sb():
    if "sb" not in st.session_state:
        st.session_state["sb"] = create_client(
            st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"]
        )
    return st.session_state["sb"]


# ---------- sesión ----------

def esta_logueado() -> bool:
    return "persona" in st.session_state


def persona() -> dict:
    return st.session_state["persona"]


def _cargar_persona(client, user_id: str) -> None:
    filas = (
        client.table("dim_persona").select("*").eq("user_id", user_id).limit(1).execute().data
    )
    if not filas:
        client.auth.sign_out()
        raise RuntimeError("Tu usuario no tiene una fila en dim_persona.")
    st.session_state["persona"] = filas[0]


def login(email: str, password: str) -> None:
    client = sb()
    res = client.auth.sign_in_with_password({"email": email, "password": password})
    _cargar_persona(client, res.user.id)


def registrar(email: str, password: str, nombre: str) -> bool:
    """Crea la cuenta. Devuelve True si quedó con sesión iniciada, False si debe confirmar el correo."""
    client = sb()
    res = client.auth.sign_up(
        {"email": email, "password": password, "options": {"data": {"nombre": nombre}}}
    )
    if res.session is None:
        return False
    _cargar_persona(client, res.user.id)
    return True


# ---------- recuperar contraseña ----------
# Se usa el modo "PKCE" de Supabase con la plantilla de correo que trae por defecto:
# el enlace del correo vuelve a la app con ?code=...&recuperar=<id>, que Streamlit sí puede leer.
# Para canjear ese código hace falta una clave (code_verifier) que se genera al pedir el correo.
# Como el enlace se abre en otra sesión, la clave se guarda en la memoria del servidor (1 hora).

_VIGENCIA_ENLACE = 3600          # segundos; igual que la vigencia por defecto del correo en Supabase
_MAX_PENDIENTES = 200


class ErrorAuth(Exception):
    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@st.cache_resource
def _pendientes() -> dict:
    """Claves de recuperación pendientes, compartidas por todas las sesiones del servidor."""
    return {"lock": threading.Lock(), "datos": {}}


def _limpiar_pendientes(datos: dict) -> None:
    limite = time.time() - _VIGENCIA_ENLACE
    for rid in [r for r, (_, t) in datos.items() if t < limite]:
        del datos[rid]
    while len(datos) > _MAX_PENDIENTES:
        del datos[min(datos, key=lambda r: datos[r][1])]


def _origen_app() -> str | None:
    """Dirección base de la app (ej. https://mi-app.streamlit.app/)."""
    fijo = st.secrets.get("APP_URL")
    if fijo:
        return str(fijo).rstrip("/") + "/"
    try:
        partes = urlsplit(st.context.url)
    except Exception:
        return None
    if not partes.scheme or not partes.netloc:
        return None
    return f"{partes.scheme}://{partes.netloc}/"


def enviar_recuperacion(email: str) -> None:
    """Pide a Supabase el correo de recuperación. No revela si el correo tiene cuenta."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    rid = secrets.token_urlsafe(12)

    params = {}
    origen = _origen_app()
    if origen:
        params["redirect_to"] = f"{origen}?recuperar={rid}"

    url = st.secrets["SUPABASE_URL"].rstrip("/") + "/auth/v1/recover"
    clave = st.secrets["SUPABASE_KEY"]
    res = httpx.post(
        url,
        params=params,
        headers={"apikey": clave},
        json={"email": email, "code_challenge": challenge, "code_challenge_method": "s256"},
        timeout=20,
    )
    if res.status_code >= 400:
        try:
            cuerpo = res.json()
        except ValueError:
            cuerpo = {}
        raise ErrorAuth(
            cuerpo.get("msg") or cuerpo.get("message") or res.text,
            cuerpo.get("error_code") or cuerpo.get("code") or "",
        )

    almacen = _pendientes()
    with almacen["lock"]:
        _limpiar_pendientes(almacen["datos"])
        almacen["datos"][rid] = (verifier, time.time())


def verificar_enlace_recuperacion(codigo: str, rid: str | None) -> None:
    """Canjea el código del enlace por una sesión para cambiar la contraseña."""
    almacen = _pendientes()
    with almacen["lock"]:
        _limpiar_pendientes(almacen["datos"])
        if rid and rid in almacen["datos"]:
            candidatos = [rid]
        elif rid:
            candidatos = []
        else:
            # Si Supabase no devolvió el id (dirección no autorizada), se prueban los más recientes
            candidatos = sorted(almacen["datos"], key=lambda r: almacen["datos"][r][1], reverse=True)[:10]
        claves = [(r, almacen["datos"][r][0]) for r in candidatos]

    if not claves:
        raise ErrorAuth("El enlace ya no es válido.", "flow_state_expired")

    ultimo_error: Exception | None = None
    for r, verifier in claves:
        try:
            sb().auth.exchange_code_for_session({"auth_code": codigo, "code_verifier": verifier})
        except Exception as e:
            ultimo_error = e
            continue
        with almacen["lock"]:
            almacen["datos"].pop(r, None)
        return
    raise ultimo_error


def cambiar_clave(password: str) -> None:
    """Cambia la contraseña de la sesión actual y entra a la app."""
    client = sb()
    res = client.auth.update_user({"password": password})
    _cargar_persona(client, res.user.id)


def logout() -> None:
    try:
        sb().auth.sign_out()
    except Exception:
        pass
    for k in list(st.session_state.keys()):
        del st.session_state[k]


# ---------- lecturas ----------

def tipos() -> list[dict]:
    return sb().table("dim_tipo_restaurante").select("*").order("tipo").execute().data


def ocasiones() -> list[dict]:
    return sb().table("dim_ocasion").select("*").order("ocasion").execute().data


def restaurantes() -> list[dict]:
    return (
        sb()
        .table("dim_restaurante")
        .select("*, dim_tipo_restaurante(tipo)")
        .order("nombre")
        .execute()
        .data
    )


def mis_grupos() -> list[dict]:
    """Solo devuelve los grupos a los que perteneces (lo filtra la seguridad de la base)."""
    return sb().table("dim_grupo").select("*").order("nombre").execute().data


def miembros(grupo_id: int) -> list[dict]:
    filas = (
        sb()
        .table("grupo_miembro")
        .select("persona_id, dim_persona(persona_id, nombre, apodo, color_hex, foto_url)")
        .eq("grupo_id", grupo_id)
        .execute()
        .data
    )
    personas = [f["dim_persona"] for f in filas if f.get("dim_persona")]
    return sorted(personas, key=lambda p: (p.get("apodo") or p["nombre"]).lower())


def consulta(vista: str, filtros: dict | None = None, orden: str | None = None,
             desc: bool = False) -> list[dict]:
    """Lee una vista de medidas (v_*), con filtros de igualdad y orden opcionales."""
    q = sb().table(vista).select("*")
    for col, valor in (filtros or {}).items():
        q = q.eq(col, valor)
    if orden:
        q = q.order(orden, desc=desc)
    return q.execute().data


# ---------- escrituras: restaurantes, tipos y valoraciones ----------

def crear_tipo(tipo: str) -> None:
    sb().table("dim_tipo_restaurante").insert({"tipo": tipo}).execute()


def crear_restaurante(datos: dict) -> dict:
    return sb().table("dim_restaurante").insert(datos).execute().data[0]


def actualizar_restaurante(restaurante_id: int, datos: dict) -> None:
    res = (
        sb().table("dim_restaurante").update(datos).eq("restaurante_id", restaurante_id).execute()
    )
    if not res.data:
        raise PermissionError("Solo quien creó el restaurante puede editarlo.")


def guardar_valoracion(datos: dict | list[dict]) -> None:
    """Guarda una valoración, o varias (una por grupo) en una sola operación: si falla, no se guarda ninguna.
    Si ya valoraste ese restaurante ese día en un grupo, actualiza esa valoración."""
    sb().table("fact_valoracion").upsert(
        datos, on_conflict="grupo_id,restaurante_id,fecha_id,persona_id"
    ).execute()


# ---------- perfil ----------

def actualizar_perfil(datos: dict) -> None:
    p = persona()
    sb().table("dim_persona").update(datos).eq("persona_id", p["persona_id"]).execute()
    st.session_state["persona"] = {**p, **datos}


def subir_foto(contenido_jpeg: bytes) -> None:
    ruta = f"{persona()['user_id']}/avatar.jpg"
    bucket = sb().storage.from_("avatares")
    bucket.upload(ruta, contenido_jpeg, {"content-type": "image/jpeg", "upsert": "true"})
    url = bucket.get_public_url(ruta).rstrip("?")
    separador = "&" if "?" in url else "?"
    actualizar_perfil({"foto_url": f"{url}{separador}v={int(time.time())}"})


def quitar_foto() -> None:
    actualizar_perfil({"foto_url": None})


# ---------- grupos ----------

def crear_grupo(nombre: str, color: str) -> int:
    return sb().rpc("crear_grupo", {"p_nombre": nombre, "p_color": color}).execute().data


def editar_grupo(grupo_id: int, nombre: str, color: str) -> None:
    res = (
        sb()
        .table("dim_grupo")
        .update({"nombre": nombre, "color_hex": color})
        .eq("grupo_id", grupo_id)
        .execute()
    )
    if not res.data:
        raise PermissionError("Solo el líder puede editar el grupo.")


def agregar_miembro(grupo_id: int, correo: str) -> None:
    sb().rpc("agregar_miembro_por_correo", {"p_grupo": grupo_id, "p_correo": correo}).execute()


def quitar_miembro(grupo_id: int, persona_id: int) -> None:
    sb().rpc("quitar_miembro", {"p_grupo": grupo_id, "p_persona": persona_id}).execute()


def salir_del_grupo(grupo_id: int) -> None:
    sb().rpc("salir_del_grupo", {"p_grupo": grupo_id}).execute()


def traspasar_liderazgo(grupo_id: int, persona_id: int) -> None:
    sb().rpc("traspasar_liderazgo", {"p_grupo": grupo_id, "p_persona": persona_id}).execute()


def eliminar_grupo(grupo_id: int) -> None:
    sb().rpc("eliminar_grupo", {"p_grupo": grupo_id}).execute()


# ---------- mensajes de error ----------

def mensaje_error_auth(e: Exception) -> str:
    """Mensajes en español para los errores de inicio de sesión y recuperación."""
    codigo = getattr(e, "code", None) or ""
    texto = getattr(e, "message", None) or str(e)
    t = texto.lower()
    if (codigo in ("otp_expired", "bad_code_verifier", "flow_state_expired", "flow_state_not_found")
            or "flow state" in t or "code verifier" in t or "code challenge" in t
            or "ya no es válido" in t or ("token" in t and ("expired" in t or "invalid" in t))):
        return "El enlace no es válido o ya expiró. Pide un correo nuevo en «Olvidé mi contraseña»."
    if codigo == "same_password" or "different from the old" in t:
        return "La contraseña nueva debe ser distinta de la anterior."
    if codigo == "weak_password" or "password should" in t:
        return "La contraseña es demasiado débil. Prueba con una más larga."
    if codigo.startswith("over_") or "rate limit" in t or "security purposes" in t:
        return "Se pidieron demasiados correos seguidos. Espera unos minutos y vuelve a intentarlo."
    return f"Ocurrió un error: {texto}"


def mensaje_error(e: Exception) -> str:
    if isinstance(e, PermissionError):
        return str(e)
    codigo = getattr(e, "code", None)
    texto = getattr(e, "message", None) or str(e)
    if codigo == "P0001":          # errores escritos a propósito en las funciones SQL
        return texto
    if codigo == "23505" or "duplicate key" in texto:
        return "Ya existe un registro igual (mismo nombre y dirección)."
    if codigo == "23514":
        return "Hay un valor que no es válido (revisa las notas o el color)."
    if codigo == "42501" or "row-level security" in texto:
        return "No tienes permiso para esa operación."
    return f"Ocurrió un error: {texto}"
