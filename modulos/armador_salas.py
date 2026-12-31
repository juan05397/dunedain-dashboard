import os
import streamlit as st
import pandas as pd
import re
import datetime
import unicodedata
from database import conectar_bd, obtener_roster_activos, obtener_eventos


SALAS_OFICIALES = [
    "Sublime",
    "Eminente",
    "Célebre 1",
    "Célebre 2"
]
MAX_JUGADORES_SALA = 25
JUGADORES_POR_GRUPO = 4
MAX_GRUPOS_SALA = (MAX_JUGADORES_SALA + JUGADORES_POR_GRUPO - 1) // JUGADORES_POR_GRUPO


def capacidad_grupo(num_grupo, max_jugadores=MAX_JUGADORES_SALA, por_grupo=JUGADORES_POR_GRUPO):
    if num_grupo < 1:
        return 0
    inicio = (num_grupo - 1) * por_grupo
    if inicio >= max_jugadores:
        return 0
    return min(por_grupo, max_jugadores - inicio)


def extraer_numero_grupo_rol(rol_valor):
    if rol_valor is None or pd.isna(rol_valor):
        return None
    texto = str(rol_valor).strip()
    if not texto or texto.lower() in ("seleccione", "sin asignar"):
        return None
    # Priorizar prefijo tipo "G1: Defensa Torre Derecha" (tolerando espacios/emoji inicial)
    match = re.search(r'(?i)^\W*g\s*(\d+)\b', texto)
    if not match:
        # Respaldo: primer número encontrado de izquierda a derecha
        match = re.search(r'(\d+)', texto)
    if not match:
        return None
    num = int(match.group(1))
    return num if num >= 1 else None


def pad_visual(texto, ancho_total):
    # Calcula el ancho real: caracteres Fullwidth (F) o Wide (W) valen 2, el resto 1.
    ancho_actual = sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in texto)
    espacios_faltantes = ancho_total - ancho_actual
    return texto + " " * (espacios_faltantes if espacios_faltantes > 0 else 1)


def limpiar_rol_tabla(valor_db):
    if valor_db is None or pd.isna(valor_db):
        return "Sin asignar"
    texto = str(valor_db).strip()
    if not texto or texto.lower() == "seleccione":
        return "Sin asignar"
    return texto


def limpiar_rol_mensaje(valor_db):
    if valor_db is None or pd.isna(valor_db):
        return "SIN ASIGNAR"
    texto = str(valor_db).strip()
    if not texto or texto.lower() == "seleccione":
        return "SIN ASIGNAR"
    partes = texto.split(" ", 1)
    if len(partes) == 2 and not any(ch.isalnum() for ch in partes[0]):
        texto = partes[1].strip()
    return texto.upper() if texto else "SIN ASIGNAR"


def normalizar_sala_db(sala_db):
    if not sala_db:
        return ""
    s = str(sala_db).strip()
    if s.lower() == "no asignado":
        return "No asignado"

    # Salas oficiales actuales (tolerando mayúsculas/tildes)
    mapeo_oficial = {
        "sublime": "Sublime",
        "eminente": "Eminente",
        "celebre 1": "Célebre 1",
        "célebre 1": "Célebre 1",
        "celebre 2": "Célebre 2",
        "célebre 2": "Célebre 2"
    }
    s_lower = s.lower()
    if s_lower in mapeo_oficial:
        return mapeo_oficial[s_lower]

    # Compatibilidad con formato antiguo en consultas históricas: "Sala 1 (8 pts)"
    mapeo_puntos = {"8": "SUBLIME", "4": "EMINENTE", "2": "CELEBRE", "1": "IMPONENTE"}
    match_old = re.search(r'sala\s*(\d+)\s*\(\s*(\d+)\s*(?:pts|pt|puntos|punto)?\s*\)', s, re.IGNORECASE)
    if match_old:
        num, pts = match_old.group(1), match_old.group(2)
        return f"{num} ({mapeo_puntos.get(pts, 'SUBLIME')})"

    # Compatibilidad con formato previo en consultas históricas: "1 (SUBLIME)"
    match_new = re.search(r'(\d+)\s*\((SUBLIME|EMINENTE|CELEBRE|IMPONENTE)\)', s, re.IGNORECASE)
    if match_new:
        return f"{match_new.group(1)} ({match_new.group(2).upper()})"

    return s


def ordenar_jugadores_por_rol(jugadores, roles_tabla):
    def clave(nombre):
        rol = str(roles_tabla.get(nombre, "Sin asignar")).strip()
        sin_rol = 1 if (not rol or rol.lower() in ("sin asignar", "seleccione")) else 0
        rol_clave = "" if sin_rol else rol.lower()
        return (sin_rol, rol_clave, str(nombre).lower())

    return sorted(jugadores, key=clave)


def distribuir_jugadores_en_grupos(
    jugadores,
    roles_tabla,
    max_jugadores=MAX_JUGADORES_SALA,
    por_grupo=JUGADORES_POR_GRUPO
):
    num_grupos = (max_jugadores + por_grupo - 1) // por_grupo
    jugadores_ordenados = ordenar_jugadores_por_rol(jugadores, roles_tabla)
    grupos = {g: [] for g in range(1, num_grupos + 1)}
    sin_numero = []
    fuera_de_rango = []

    for jugador in jugadores_ordenados:
        rol_val = roles_tabla.get(jugador)
        g_num = extraer_numero_grupo_rol(rol_val)
        if g_num is None:
            sin_numero.append(jugador)
        elif g_num > num_grupos:
            fuera_de_rango.append((jugador, g_num))
        else:
            grupos[g_num].append(jugador)

    grupos_excedidos = []
    for g in range(1, num_grupos + 1):
        cap = capacidad_grupo(g, max_jugadores, por_grupo)
        if len(grupos[g]) > cap:
            grupos_excedidos.append((g, len(grupos[g]), cap))

    # Ubicar roles sin número o fuera de rango en el primer hueco libre para que no desaparezcan de la vista
    pendientes = list(sin_numero) + [jug for jug, _ in fuera_de_rango]
    for jugador in pendientes:
        colocado = False
        for g in range(1, num_grupos + 1):
            cap = capacidad_grupo(g, max_jugadores, por_grupo)
            if len(grupos[g]) < cap:
                grupos[g].append(jugador)
                colocado = True
                break
        if not colocado and num_grupos >= 1:
            grupos[num_grupos].append(jugador)

    return grupos, grupos_excedidos, fuera_de_rango, sin_numero


def validar_grupos_por_sala(
    df_planilla,
    max_jugadores=MAX_JUGADORES_SALA,
    por_grupo=JUGADORES_POR_GRUPO
):
    if df_planilla is None or df_planilla.empty:
        return [], [], []

    conteo = {}
    grupos_fuera_rango = []
    roles_sin_numero = []

    for _, row in df_planilla.iterrows():
        sala = str(row.get("Sala de Guerra", "")).strip()
        if not sala or sala == "No asignado":
            continue
        rol = row.get("Rol")
        rol_txt = "" if (rol is None or pd.isna(rol)) else str(rol).strip()
        if not rol_txt or rol_txt.lower() in ("seleccione", "sin asignar"):
            continue
        nombre = str(row.get("Nombre", "")).strip()
        g_num = extraer_numero_grupo_rol(rol_txt)
        if g_num is None:
            roles_sin_numero.append((sala, nombre, rol_txt))
        elif capacidad_grupo(g_num, max_jugadores, por_grupo) == 0:
            grupos_fuera_rango.append((sala, nombre, rol_txt, g_num))
        else:
            clave = (sala, g_num)
            conteo[clave] = conteo.get(clave, 0) + 1

    orden_salas = {s: idx for idx, s in enumerate(SALAS_OFICIALES)}
    grupos_excedidos = []
    for (sala, g_num), cant in sorted(
        conteo.items(),
        key=lambda item: (orden_salas.get(item[0][0], 999), item[0][0], item[0][1])
    ):
        cap = capacidad_grupo(g_num, max_jugadores, por_grupo)
        if cant > cap:
            grupos_excedidos.append((sala, g_num, cant, cap))

    return grupos_excedidos, grupos_fuera_rango, roles_sin_numero


def construir_filas_sala(
    grupos_dict,
    datos_jugadores,
    roles_tabla,
    max_jugadores=MAX_JUGADORES_SALA,
    por_grupo=JUGADORES_POR_GRUPO
):
    num_grupos = (max_jugadores + por_grupo - 1) // por_grupo
    filas_tabla = []
    reso_total = 0
    ipvp_total = 0.0
    ic_total = 0

    for g in range(1, num_grupos + 1):
        grupo_label = f"Grupo {g}"
        cap = capacidad_grupo(g, max_jugadores, por_grupo)
        lista_g = grupos_dict.get(g, []) if isinstance(grupos_dict, dict) else []
        n_filas = max(cap, len(lista_g))

        for pos in range(n_filas):
            if pos < len(lista_g):
                jugador = lista_g[pos]
                info = datos_jugadores.get(jugador, {})
                rol = limpiar_rol_tabla(roles_tabla.get(jugador))
                clase = info.get('clase', '---')
                reso = int(info.get('resonancia') or 0)
                ipvp_raw = info.get('ipvp')
                ipvp = round(float(ipvp_raw), 3) if ipvp_raw is not None and not pd.isna(ipvp_raw) else 0.0
                ic = int(info.get('ic') or 0)

                reso_total += reso
                ipvp_total += ipvp
                ic_total += ic

                filas_tabla.append({
                    "Grupo": grupo_label,
                    "Rol": rol,
                    "Jugador": jugador,
                    "Clase": clase,
                    "Resonancia": reso,
                    "iPVP": ipvp,
                    "IC": ic
                })
            else:
                filas_tabla.append({
                    "Grupo": grupo_label,
                    "Rol": "---",
                    "Jugador": "---",
                    "Clase": "---",
                    "Resonancia": None,
                    "iPVP": None,
                    "IC": None
                })

    return filas_tabla, reso_total, round(ipvp_total, 3), ic_total


def generar_resumen_salas(grupos_por_sala, datos_jugadores, roles_tabla):
    resumen_texto = "⚔️ DISTRIBUCIÓN DE SALAS ⚔️\n\n"
    for sala in SALAS_OFICIALES:
        grupos = grupos_por_sala.get(sala, {})
        total_sala = sum(len(lista) for lista in grupos.values())
        if total_sala == 0:
            continue

        resumen_texto += f"🏛️ SALA {sala.upper()} ({total_sala}/{MAX_JUGADORES_SALA})\n"
        num_jugador = 1
        for g_idx in sorted(grupos.keys()):
            bloque = grupos[g_idx]
            if not bloque:
                continue
            resumen_texto += f"▸ Grupo {g_idx}\n"
            for jugador in bloque:
                clase_jug = datos_jugadores.get(jugador, {}).get('clase', '---')
                rol_jug = limpiar_rol_tabla(roles_tabla.get(jugador))
                resumen_texto += f"  {num_jugador}. {jugador} ({clase_jug}) — {rol_jug}\n"
                num_jugador += 1
        resumen_texto += "\n"

    return resumen_texto.strip()


def formatear_fecha_mensaje(fecha_val):
    if not fecha_val:
        return datetime.date.today().strftime("%d/%m/%Y")
    if isinstance(fecha_val, datetime.datetime):
        return fecha_val.strftime("%d/%m/%Y")
    if isinstance(fecha_val, datetime.date):
        return fecha_val.strftime("%d/%m/%Y")
    texto = str(fecha_val).strip()[:10]
    try:
        return datetime.datetime.strptime(texto, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return texto


def construir_mensaje_guerra(jugador, fecha_fmt, nombre_sala, num_grupo, rol_asignado, clase_asignada, clan_nombre):
    return (
        f"Hola *{jugador}* 👋\n\n"
        f"Te recuerdo que *hoy tenemos Guerra Sombría {fecha_fmt} a las 19:30 HS.* ⚔️🔥\n\n"
        f"Contamos especialmente con tu apoyo en:\n\n"
        f"🏛️ *SALA {nombre_sala.upper()}*\n"
        f"👥 *GRUPO {num_grupo} - {rol_asignado}*\n"
        f"🛡️ *CLASE {clase_asignada}*\n\n"
        f"Atte.\n"
        f"*Admin. {clan_nombre}*"
    )


@st.cache_data(ttl=60)
def obtener_fechas_asistencia_evento(evento_id, clan_id=None):
    if clan_id is None:
        try:
            clan_id = st.session_state.get('clan_id', 1)
        except Exception:
            clan_id = 1
    conexion_as = conectar_bd()
    cursor_as = conexion_as.cursor()
    cursor_as.execute(
        """
        SELECT DISTINCT a.fecha
        FROM asistencia a
        JOIN miembros m ON a.miembro_id = m.id
        WHERE a.evento_id = ? AND m.clan_id = ? AND COALESCE(a.clan_id, m.clan_id) = ?
        ORDER BY a.fecha DESC
        """,
        (int(evento_id), int(clan_id), int(clan_id))
    )
    fechas = [r[0] for r in cursor_as.fetchall() if r[0] is not None]
    conexion_as.close()
    return fechas


@st.cache_data(ttl=60)
def obtener_distribucion_salas_evento(evento_id, fecha_str, clan_id=None):
    if clan_id is None:
        try:
            clan_id = st.session_state.get('clan_id', 1)
        except Exception:
            clan_id = 1
    conexion_as = conectar_bd()
    query_dist = """
        SELECT m.nombre, a.sala_asignada, a.habilidad
        FROM asistencia a
        JOIN miembros m ON a.miembro_id = m.id
        WHERE a.evento_id = ? AND a.fecha = ? AND m.estado = 'Activo' AND m.clan_id = ? AND COALESCE(a.clan_id, m.clan_id) = ?
    """
    df_dist = pd.read_sql_query(query_dist, conexion_as, params=(int(evento_id), str(fecha_str), int(clan_id), int(clan_id)))
    conexion_as.close()
    return df_dist


def _limpiar_estado_salas():
    for nombre_sala in SALAS_OFICIALES:
        if nombre_sala in st.session_state:
            del st.session_state[nombre_sala]


def mostrar():
    st.title("🗺️ Armador de Salas - Guerra Sombría")
    st.markdown(
        f"Distribuye jugadores en las 4 salas oficiales (**Sublime**, **Eminente**, **Célebre 1** y **Célebre 2**), hasta **{MAX_JUGADORES_SALA} jugadores por sala** sin repeticiones."
    )

    # 1. Control de estado y limpieza al cambiar de clan o de evento
    clan_actual_armador = int(st.session_state.get('clan_id', 1))
    if 'ultimo_clan_armador' not in st.session_state:
        st.session_state['ultimo_clan_armador'] = clan_actual_armador
    if st.session_state['ultimo_clan_armador'] != clan_actual_armador:
        _limpiar_estado_salas()
        st.session_state['last_db_hash_armador'] = None
        st.session_state['ultimo_clan_armador'] = clan_actual_armador

    if 'ultimo_evento_seleccionado' not in st.session_state:
        st.session_state['ultimo_evento_seleccionado'] = None

    if 'selector_evento_armador' in st.session_state:
        evento_actual = st.session_state['selector_evento_armador']
        if evento_actual != st.session_state['ultimo_evento_seleccionado']:
            _limpiar_estado_salas()
            st.session_state['ultimo_evento_seleccionado'] = evento_actual
            st.rerun()

    try:
        df_activos = obtener_roster_activos(clan_actual_armador)
    except Exception as e:
        st.error(f"Error al conectar con la base de datos: {e}")
        return

    if df_activos.empty:
        st.info("No hay miembros activos registrados para armar las salas.")
        return

    nombres_activos = df_activos['nombre'].tolist()
    set_nombres_activos = set(nombres_activos)
    datos_jugadores = df_activos.set_index('nombre').to_dict('index')
    nombres_activos_normalizados = {str(n).strip().lower(): n for n in nombres_activos}

    # ==========================================
    # PRECARGA AUTOMÁTICA DE EVENTOS Y SALAS
    # ==========================================
    try:
        df_eventos = obtener_eventos()
    except Exception as e:
        df_eventos = pd.DataFrame()
        st.error(f"Error al obtener los eventos: {e}")

    evento_id = None
    evento_seleccionado = None
    fecha_seleccionada = None
    distribucion_salas = {}
    roles_tabla_jugadores = {}
    roles_mensaje_jugadores = {}

    if not df_eventos.empty:
        indice_defecto = 0
        try:
            dias_es = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
            dias_es_sin_tilde = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]

            dia_actual_es = dias_es[datetime.date.today().weekday()]
            dia_actual_es_sin = dias_es_sin_tilde[datetime.date.today().weekday()]

            for idx, row in df_eventos.iterrows():
                nombre_ev_lower = str(row['nombre']).lower()
                if dia_actual_es in nombre_ev_lower or dia_actual_es_sin in nombre_ev_lower:
                    indice_defecto = idx
                    break
            else:
                indice_defecto = 0
        except Exception:
            indice_defecto = 0

        col_sel1, col_sel2 = st.columns([2, 1])

        with col_sel1:
            evento_seleccionado = st.selectbox(
                "Seleccionar Evento para Precargar Salas:",
                options=df_eventos['nombre'],
                index=indice_defecto,
                key='selector_evento_armador'
            )

        if st.session_state['ultimo_evento_seleccionado'] is None:
            st.session_state['ultimo_evento_seleccionado'] = evento_seleccionado

        evento_id = df_eventos[df_eventos['nombre'] == evento_seleccionado]['id'].values[0]

        fechas_registradas = []
        try:
            fechas_registradas = obtener_fechas_asistencia_evento(int(evento_id), clan_actual_armador)
        except Exception as e:
            st.error(f"Error al obtener fechas del evento: {e}")

        with col_sel2:
            if fechas_registradas:
                fecha_seleccionada = st.selectbox(
                    "Fecha Registrada:",
                    options=fechas_registradas,
                    index=0,
                    key='selector_fecha_armador'
                )
            else:
                st.selectbox("Fecha Registrada:", options=["Sin registros"], disabled=True)
                fecha_seleccionada = None

        if fecha_seleccionada:
            try:
                df_dist = obtener_distribucion_salas_evento(int(evento_id), str(fecha_seleccionada), clan_actual_armador)

                if not df_dist.empty:
                    for _, row in df_dist.iterrows():
                        sala_raw = row['sala_asignada']
                        nombre_raw = row['nombre']
                        rol_raw = row['habilidad'] if 'habilidad' in row else None

                        if sala_raw:
                            sala_norm = normalizar_sala_db(sala_raw)
                            if sala_norm in SALAS_OFICIALES:
                                if sala_norm not in distribucion_salas:
                                    distribucion_salas[sala_norm] = []
                                distribucion_salas[sala_norm].append(nombre_raw)

                        roles_tabla_jugadores[nombre_raw] = limpiar_rol_tabla(rol_raw)
                        roles_mensaje_jugadores[nombre_raw] = limpiar_rol_mensaje(rol_raw)
            except Exception as e:
                st.error(f"Error al cargar la asignación de salas: {e}")

        # --- AUTO-SINCRONIZACIÓN DE CACHÉ (INVALIDACIÓN DE MEMORIA) ---
        distribucion_estable = {s: sorted(players) for s, players in distribucion_salas.items()}
        roles_estable = sorted(roles_tabla_jugadores.items())
        current_db_hash = f"{clan_actual_armador}_{evento_id}_{fecha_seleccionada}_{sorted(distribucion_estable.items())}_{roles_estable}"

        last_db_hash = st.session_state.get('last_db_hash_armador')

        if last_db_hash != current_db_hash:
            _limpiar_estado_salas()
            st.session_state['last_db_hash_armador'] = current_db_hash
            st.rerun()

        col_info, col_btn = st.columns([3, 1])
        with col_info:
            if fecha_seleccionada and distribucion_salas:
                st.info(f"💡 Se ha precargado la distribución del evento para el **{fecha_seleccionada}**.")
            elif fecha_seleccionada:
                st.info(f"ℹ️ No hay jugadores asignados en las salas actuales para la fecha **{fecha_seleccionada}**.")
            else:
                st.info("ℹ️ No hay registros de asistencia para este evento.")
        with col_btn:
            if st.button("🔄 Recargar Asignaciones", use_container_width=True):
                _limpiar_estado_salas()
                st.session_state['last_db_hash_armador'] = None
                st.rerun()

    # ==========================================
    # DEDUPLICACIÓN GLOBAL E INICIALIZACIÓN DE ESTADO
    # ==========================================
    defaults_por_sala = {}
    ya_usados_default = set()
    for nombre_sala in SALAS_OFICIALES:
        lista_sala = []
        for p_raw in distribucion_salas.get(nombre_sala, []):
            p_clean = str(p_raw).strip().lower()
            if p_clean in nombres_activos_normalizados:
                nombre_canon = nombres_activos_normalizados[p_clean]
                if nombre_canon not in ya_usados_default and len(lista_sala) < MAX_JUGADORES_SALA:
                    lista_sala.append(nombre_canon)
                    ya_usados_default.add(nombre_canon)
        defaults_por_sala[nombre_sala] = lista_sala

    ya_usados_estado = set()
    for nombre_sala in SALAS_OFICIALES:
        if nombre_sala not in st.session_state:
            st.session_state[nombre_sala] = list(defaults_por_sala[nombre_sala])

        limpia = []
        for p in st.session_state[nombre_sala]:
            if p in set_nombres_activos and p not in ya_usados_estado and len(limpia) < MAX_JUGADORES_SALA:
                limpia.append(p)
                ya_usados_estado.add(p)
        st.session_state[nombre_sala] = limpia

    selecciones_actuales = {s: list(st.session_state.get(s, [])) for s in SALAS_OFICIALES}
    grupos_por_sala = {}
    todos_seleccionados = []

    # ==========================================
    # RENDERIZADO DE LAS 4 SALAS (UNA DEBAJO DE OTRA)
    # ==========================================
    for nombre_sala in SALAS_OFICIALES:
        st.markdown(f"### 🏆 {nombre_sala}")

        ocupados_otras = {
            p
            for otra_sala, lista in selecciones_actuales.items()
            if otra_sala != nombre_sala
            for p in lista
        }
        opciones_disponibles = [n for n in nombres_activos if n not in ocupados_otras]

        seleccion = st.multiselect(
            f"Jugadores {nombre_sala}",
            options=opciones_disponibles,
            max_selections=MAX_JUGADORES_SALA,
            key=nombre_sala,
            label_visibility="collapsed",
            placeholder=f"🔍 Buscar jugador (máx. {MAX_JUGADORES_SALA})..."
        )

        selecciones_actuales[nombre_sala] = list(seleccion)
        grupos_sala, grupos_excedidos, fuera_de_rango, sin_numero = distribuir_jugadores_en_grupos(
            seleccion,
            roles_tabla_jugadores,
            max_jugadores=MAX_JUGADORES_SALA,
            por_grupo=JUGADORES_POR_GRUPO
        )
        grupos_por_sala[nombre_sala] = grupos_sala
        jugadores_en_sala = [p for g in sorted(grupos_sala.keys()) for p in grupos_sala[g]]
        todos_seleccionados.extend(jugadores_en_sala)

        if grupos_excedidos:
            detalles_exc = "\n".join(
                [f"- **Grupo {g}**: tiene {cant} jugadores asignados (máximo {cap})" for g, cant, cap in grupos_excedidos]
            )
            st.error(f"🚫 **Cupo excedido en {nombre_sala}:**\n\n{detalles_exc}")

        if fuera_de_rango:
            detalles_fr = ", ".join([f"{j} (G{g})" for j, g in fuera_de_rango])
            st.error(
                f"🚫 **Grupo fuera de rango en {nombre_sala}** (máximo Grupo {MAX_GRUPOS_SALA}): {detalles_fr}."
            )

        if sin_numero:
            st.warning(
                f"⚠️ Los siguientes jugadores en **{nombre_sala}** no tienen número de grupo en su Rol "
                f"(se ubicaron en el primer espacio libre): {', '.join(sin_numero)}"
            )

        filas_tabla, reso_total, ipvp_total, ic_total = construir_filas_sala(
            grupos_sala,
            datos_jugadores,
            roles_tabla_jugadores,
            max_jugadores=MAX_JUGADORES_SALA,
            por_grupo=JUGADORES_POR_GRUPO
        )

        df_sala = pd.DataFrame(filas_tabla)

        st.dataframe(
            df_sala,
            column_config={
                "Grupo": st.column_config.TextColumn("Grupo", width="small"),
                "Rol": st.column_config.TextColumn("Rol", width="medium"),
                "Jugador": st.column_config.TextColumn("Jugador", width="medium"),
                "Clase": st.column_config.TextColumn("Clase", width="medium"),
                "Resonancia": st.column_config.NumberColumn("Resonancia", format="%d", width="small"),
                "iPVP": st.column_config.NumberColumn("iPVP", format="%.3f", width="small"),
                "IC": st.column_config.NumberColumn("IC", format="%d", width="small"),
            },
            hide_index=True,
            use_container_width=True
        )

        if jugadores_en_sala:
            ipvp_promedio = ipvp_total / len(jugadores_en_sala)
            ic_promedio = int(ic_total / len(jugadores_en_sala))
            st.markdown(
                f"<div style='text-align: center; font-size: 0.9em; padding-bottom: 10px; color: #a0a0a0;'>"
                f"👥 Jugadores: <b>{len(jugadores_en_sala)}/{MAX_JUGADORES_SALA}</b> | "
                f"💎 Reso Total: <b>{reso_total:,}</b> | "
                f"🎯 iPVP Prom: <b>{ipvp_promedio:.3f}</b> | "
                f"⚔️ IC Prom: <b>{ic_promedio:,}</b></div>",
                unsafe_allow_html=True
            )
        else:
            st.write("")

        st.divider()

    # ==========================================
    # RESUMEN GENERAL DE SALAS
    # ==========================================
    st.subheader("📋 Resumen General de Salas")
    st.info("💡 Copia este bloque para compartir el listado completo organizado por sala y grupo.")

    if len(todos_seleccionados) > 0:
        resumen_texto = generar_resumen_salas(grupos_por_sala, datos_jugadores, roles_tabla_jugadores)
        st.code(resumen_texto, language="text")
        st.divider()
    else:
        st.info("ℹ️ Asigna al menos un jugador en las salas de arriba para visualizar y copiar el resumen consolidado.")
        st.divider()

    # ==========================================
    # MENSAJES INDIVIDUALES PARA WHATSAPP / DISCORD
    # ==========================================
    st.subheader("📱 Mensajes Individuales para WhatsApp / Discord")
    st.info("💡 Despliega la sala correspondiente para copiar el mensaje individual de cada jugador.")

    if len(todos_seleccionados) > 0:
        evento_nombre_str = str(evento_seleccionado).lower() if evento_seleccionado else ""
        es_vigilia = "vigilia" in evento_nombre_str or "rito" in evento_nombre_str

        if es_vigilia:
            contenido_descarga = "⚔️ MENSAJES DE VIGILIA DE ESPADAS / RITO ⚔️\n" + "=" * 50 + "\n\n"
            nombre_archivo_descarga = f"Mensajes_Vigilia_{datetime.date.today()}.txt"
        else:
            contenido_descarga = "⚔️ MENSAJES DE GUERRA SOMBRÍA ⚔️\n" + "=" * 50 + "\n\n"
            nombre_archivo_descarga = f"Mensajes_Guerra_{datetime.date.today()}.txt"

        fecha_evento_fmt = formatear_fecha_mensaje(fecha_seleccionada)

        for nombre_sala in SALAS_OFICIALES:
            grupos_sala = grupos_por_sala.get(nombre_sala, {})
            total_sala = sum(len(lista) for lista in grupos_sala.values())

            if total_sala > 0:
                with st.expander(f"Mensajes para SALA {nombre_sala.upper()} ({total_sala} jugadores)"):
                    clan_nombre_actual = st.session_state.get('clan_nombre', 'Clan')

                    for num_grupo in sorted(grupos_sala.keys()):
                        for jugador in grupos_sala[num_grupo]:
                            st.markdown(f"**Para el jugador: {jugador}**")

                            clase_asignada = datos_jugadores.get(jugador, {}).get('clase', 'Desconocida')
                            rol_asignado = roles_mensaje_jugadores.get(jugador, "SIN ASIGNAR")

                            if es_vigilia:
                                mensaje = (
                                    f"Hola *{jugador}* 👋\n\n"
                                    f"Te recuerdo que *hoy tenemos Vigilia de Espadas a las 20:00 hs. server* ⚔️🔥\n\n"
                                    f"Contamos especialmente con tu apoyo en:\n\n"
                                    f"🏛️ *SALA {nombre_sala.upper()}*\n"
                                    f"🛡️ *CLASE {clase_asignada}*\n"
                                    f"*ROL {rol_asignado}*\n\n"
                                    f"Tu participación es muy importante para el equipo y necesitamos que estés preparado para cumplir con esta función. 💪\n\n"
                                    f"¡Muchas gracias por tu compromiso y por darlo todo por el clan! ❤️🔥\n\n"
                                    f"*¡Vamos con toda por la victoria! 🏆🔥*\n\n"
                                    f"Atte.\n"
                                    f"*Admin. {clan_nombre_actual}*"
                                )
                            else:
                                mensaje = construir_mensaje_guerra(
                                    jugador,
                                    fecha_evento_fmt,
                                    nombre_sala,
                                    num_grupo,
                                    rol_asignado,
                                    clase_asignada,
                                    clan_nombre_actual
                                )

                            st.code(mensaje, language="text")

                            contenido_descarga += f"--- Copiar mensaje de: {jugador} ---\n"
                            contenido_descarga += mensaje + "\n\n" + "=" * 50 + "\n\n"

        st.divider()
        st.download_button(
            label="📥 Descarga Listado",
            data=contenido_descarga,
            file_name=nombre_archivo_descarga,
            mime="text/plain",
            disabled=len(todos_seleccionados) == 0,
            use_container_width=True
        )
    else:
        st.info("Comienza a asignar jugadores en la parte superior para generar los mensajes de forma automática.")
        st.divider()
        st.download_button(
            label="📥 Descarga Listado",
            data="",
            file_name="vacio.txt",
            disabled=True,
            use_container_width=True
        )


try:
    _loaded_mtime = os.path.getmtime(__file__)
except OSError:
    _loaded_mtime = None
