import streamlit as st
import pandas as pd
import re
import datetime
import unicodedata
from database import conectar_bd, obtener_roster_activos, obtener_eventos


def pad_visual(texto, ancho_total):
    # Calcula el ancho real: caracteres Fullwidth (F) o Wide (W) valen 2, el resto 1.
    ancho_actual = sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in texto)
    espacios_faltantes = ancho_total - ancho_actual
    return texto + " " * (espacios_faltantes if espacios_faltantes > 0 else 1)


def normalizar_sala_db(sala_db):
    if not sala_db: return ""
    s = sala_db.strip()
    if s.lower() == "no asignado": return "No asignado"

    # Detectar formato antiguo: "Sala 1 (8 pts)" y mapearlo al nuevo
    mapeo_puntos = {"8": "SUBLIME", "4": "EMINENTE", "2": "CELEBRE", "1": "IMPONENTE"}
    import re
    match_old = re.search(r'sala\s*(\d+)\s*\(\s*(\d+)\s*(?:pts|pt|puntos|punto)?\s*\)', s, re.IGNORECASE)
    if match_old:
        num, pts = match_old.group(1), match_old.group(2)
        return f"{num} ({mapeo_puntos.get(pts, 'SUBLIME')})"

    # Detectar formato nuevo: "1 (SUBLIME)"
    match_new = re.search(r'(\d+)\s*\((SUBLIME|EMINENTE|CELEBRE|IMPONENTE)\)', s, re.IGNORECASE)
    if match_new:
        return f"{match_new.group(1)} ({match_new.group(2).upper()})"

    return s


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


def mostrar():
    st.title("🗺️ Armador de Salas - Guerra Sombría")
    st.markdown(
        "Busca a los jugadores en el recuadro y el sistema armará las tablas automáticamente simulando tu Excel.")

    # 1. Estructura de salas para control de estado
    estructura_salas = [
        {"puntos": 8, "cantidad": 3, "nombre": "SUBLIME"},
        {"puntos": 4, "cantidad": 3, "nombre": "EMINENTE"},
        {"puntos": 2, "cantidad": 3, "nombre": "CELEBRE"},
        {"puntos": 1, "cantidad": 3, "nombre": "IMPONENTE"}
    ]

    # 2. Control de estado y limpieza al cambiar de evento o de clan
    clan_actual_armador = int(st.session_state.get('clan_id', 1))
    if 'ultimo_clan_armador' not in st.session_state:
        st.session_state['ultimo_clan_armador'] = clan_actual_armador
    if st.session_state['ultimo_clan_armador'] != clan_actual_armador:
        for categoria in estructura_salas:
            for i in range(categoria["cantidad"]):
                nombre_sala = f"{i+1} ({categoria['nombre']})"
                if nombre_sala in st.session_state:
                    del st.session_state[nombre_sala]
        st.session_state['ultimo_clan_armador'] = clan_actual_armador

    if 'ultimo_evento_seleccionado' not in st.session_state:
        st.session_state['ultimo_evento_seleccionado'] = None

    if 'selector_evento_armador' in st.session_state:
        evento_actual = st.session_state['selector_evento_armador']
        if evento_actual != st.session_state['ultimo_evento_seleccionado']:
            # Limpiar todas las claves de las salas de st.session_state
            for categoria in estructura_salas:
                for i in range(categoria["cantidad"]):
                    nombre_sala = f"{i+1} ({categoria['nombre']})"
                    if nombre_sala in st.session_state:
                        del st.session_state[nombre_sala]
            
            # Guardar el nuevo evento y forzar rerun
            st.session_state['ultimo_evento_seleccionado'] = evento_actual
            st.rerun()

    try:
        df_activos = obtener_roster_activos()
    except Exception as e:
        st.error(f"Error al conectar con la base de datos: {e}")
        return

    if df_activos.empty:
        st.info("No hay miembros activos registrados para armar las salas.")
        return

    nombres_activos = df_activos['nombre'].tolist()
    datos_jugadores = df_activos.set_index('nombre').to_dict('index')

    # Crear mapeo de nombres activos normalizados para comparación segura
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
    distribucion_salas = {}
    habilidades_jugadores = {}
    fecha_mas_reciente = None

    if not df_eventos.empty:
        # Calcular el índice por defecto según el día de la semana actual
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
                # Si no coincide con el día de la semana, seleccionar el primer evento (ej. Guerra de Sombras Jueves)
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
        
        # Sincronizar el primer valor al iniciar
        if st.session_state['ultimo_evento_seleccionado'] is None:
            st.session_state['ultimo_evento_seleccionado'] = evento_seleccionado
            
        evento_id = df_eventos[df_eventos['nombre'] == evento_seleccionado]['id'].values[0]
        
        # Obtener todas las fechas registradas para este evento
        fechas_registradas = []
        try:
            fechas_registradas = obtener_fechas_asistencia_evento(int(evento_id))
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
                df_dist = obtener_distribucion_salas_evento(int(evento_id), str(fecha_seleccionada))
                
                if not df_dist.empty:
                    for _, row in df_dist.iterrows():
                        sala_raw = row['sala_asignada']
                        nombre_raw = row['nombre']
                        if sala_raw:
                            sala_norm = normalizar_sala_db(sala_raw)
                            if sala_norm != 'No asignado':
                                if sala_norm not in distribucion_salas:
                                    distribucion_salas[sala_norm] = []
                                distribucion_salas[sala_norm].append(nombre_raw)

                        habilidad_raw = row['habilidad'] if 'habilidad' in row and pd.notna(row['habilidad']) and row['habilidad'] != 'Seleccione' else "ROCA"
                        habilidad_limpia = habilidad_raw.split(" ", 1)[1] if " " in str(habilidad_raw) else str(habilidad_raw)
                        habilidades_jugadores[nombre_raw] = habilidad_limpia.upper()
            except Exception as e:
                st.error(f"Error al cargar la asignación de salas: {e}")

        # --- AUTO-SINCRONIZACIÓN DE CACHÉ (INVALIDACIÓN DE MEMORIA) ---
        # Incluimos evento_id y fecha_seleccionada en el hash para que cualquier cambio invalide el estado
        distribucion_estable = {s: sorted(players) for s, players in distribucion_salas.items()}
        current_db_hash = f"{evento_id}_{fecha_seleccionada}_{sorted(distribucion_estable.items())}"
        
        last_db_hash = st.session_state.get('last_db_hash_armador')
        
        if last_db_hash != current_db_hash:
            # Borrar de session_state las claves de las salas para obligar a tomar los nuevos defaults de la BD
            for categoria in estructura_salas:
                for i in range(categoria["cantidad"]):
                    nombre_sala = f"{i+1} ({categoria['nombre']})"
                    if nombre_sala in st.session_state:
                        del st.session_state[nombre_sala]
            
            # Guardar el nuevo hash y forzar rerun
            st.session_state['last_db_hash_armador'] = current_db_hash
            st.rerun()

        # Mensajes de estado sobre la precarga
        col_info, col_btn = st.columns([3, 1])
        with col_info:
            if fecha_seleccionada and distribucion_salas:
                st.info(f"💡 Se ha precargado la distribución del evento para el **{fecha_seleccionada}**.")
            elif fecha_seleccionada:
                st.info(f"ℹ️ No hay jugadores con salas asignadas para el evento en la fecha **{fecha_seleccionada}**.")
            else:
                st.info("ℹ️ No hay registros de asistencia para este evento.")
        with col_btn:
            if st.button("🔄 Recargar Asignaciones", use_container_width=True):
                for categoria in estructura_salas:
                    for i in range(categoria["cantidad"]):
                        nombre_sala = f"{i+1} ({categoria['nombre']})"
                        if nombre_sala in st.session_state:
                            del st.session_state[nombre_sala]
                st.session_state['last_db_hash_armador'] = None
                st.rerun()

    selecciones_globales = {}
    todos_seleccionados = []

    # ==========================================
    # CONSTRUCTOR DE LA INTERFAZ ESTILO EXCEL
    # ==========================================
    for categoria in estructura_salas:
        st.markdown(f"### 🏆 {categoria['nombre']}")

        cols = st.columns(3)

        for i in range(categoria["cantidad"]):
            nombre_sala = f"{i+1} ({categoria['nombre']})"

            with cols[i]:
                st.markdown(
                    f"<h5 style='text-align: center; color: #4DA8DA;'>{nombre_sala}</h5>", unsafe_allow_html=True)

                # Obtener los jugadores asignados previamente a esta sala (solo si siguen activos en el sistema)
                default_jugadores = []
                for p_raw in distribucion_salas.get(nombre_sala, []):
                    p_clean = str(p_raw).strip().lower()
                    if p_clean in nombres_activos_normalizados:
                        default_jugadores.append(nombres_activos_normalizados[p_clean])

                seleccion = st.multiselect(
                    f"Jugadores {nombre_sala}",
                    options=nombres_activos,
                    default=default_jugadores,
                    max_selections=8,
                    key=nombre_sala,
                    label_visibility="collapsed",
                    placeholder="🔍 Buscar jugador..."
                )

                selecciones_globales[nombre_sala] = seleccion
                todos_seleccionados.extend(seleccion)

                filas_tabla = []
                reso_total = 0
                ic_total = 0

                for j in range(8):
                    if j < len(seleccion):
                        jugador = seleccion[j]
                        reso = datos_jugadores[jugador]['resonancia']
                        ic = datos_jugadores[jugador]['ic']
                        clase = datos_jugadores[jugador]['clase']

                        reso_total += reso
                        ic_total += ic

                        filas_tabla.append(
                            {"#": j+1, "Jugador": jugador, "Reso": reso, "Clase": clase})
                    else:
                        filas_tabla.append(
                            {"#": j+1, "Jugador": "---", "Reso": None, "Clase": "---"})

                df_sala = pd.DataFrame(filas_tabla)

                st.dataframe(
                    df_sala,
                    column_config={
                        "#": st.column_config.NumberColumn(width="small"),
                        "Jugador": st.column_config.TextColumn(width="medium"),
                        "Reso": st.column_config.NumberColumn(width="small"),
                        "Clase": st.column_config.TextColumn(width="medium"),
                    },
                    hide_index=True,
                    use_container_width=True
                )

                if seleccion:
                    ic_promedio = int(ic_total / len(seleccion))
                    st.markdown(
                        f"<div style='text-align: center; font-size: 0.9em; padding-bottom: 15px; color: #a0a0a0;'>💎 Reso Total: <b>{reso_total:,}</b> | ⚔️ IC Prom: <b>{ic_promedio:,}</b></div>", unsafe_allow_html=True)
                else:
                    st.write("")

        st.divider()

    # ==========================================
    # VALIDACIONES Y GENERADOR DE TEXTO (BLOQUE MONOSPACIADO)
    # ==========================================
    duplicados = set(
        [x for x in todos_seleccionados if todos_seleccionados.count(x) > 1])
    if duplicados:
        st.error(
            f"⚠️ ¡Atención! Has asignado a los siguientes jugadores en más de una sala: **{', '.join(duplicados)}**")

    st.subheader("📋 Resumen General de Salas")
    st.info("💡 Copia este bloque para compartir el listado completo y general de las salas armadas.")

    if len(todos_seleccionados) > 0:
        resumen_texto = "⚔️ DISTRIBUCIÓN DE SALAS ⚔️\n\n"
        
        for categoria in estructura_salas:
            cat_nombre = categoria["nombre"]
            cantidad = categoria["cantidad"]
            
            # Generar los keys de las salas para esta categoría
            nombres_salas = [f"{i+1} ({cat_nombre})" for i in range(cantidad)]
            
            # Validar si al menos una de las 3 salas de esta categoría tiene jugadores asignados
            if any(len(selecciones_globales.get(sala, [])) > 0 for sala in nombres_salas):
                
                # 1. Imprimir los encabezados de las salas lado a lado (ancho ampliado a 44)
                encabezados = [
                    pad_visual(f"🏛️ SALA {cat_nombre} {i+1}", 44) + (" | " if i < cantidad - 1 else "") 
                    for i in range(cantidad)
                ]
                resumen_texto += "".join(encabezados) + "\n"
                
                # 2. Imprimir los jugadores con su clase iterando fila por fila (hasta 8)
                for i in range(8):
                    fila_texto = ""
                    for x, sala in enumerate(nombres_salas):
                        lista_jugadores = selecciones_globales.get(sala, [])
                        
                        if i < len(lista_jugadores):
                            jugador_nom = lista_jugadores[i]
                            clase_jug = datos_jugadores.get(jugador_nom, {}).get('clase', '---')
                            jugador_str = f"{i+1}. {jugador_nom} ({clase_jug})"
                        else:
                            jugador_str = f"{i+1}. ---"
                        
                        if x < cantidad - 1:
                            fila_texto += pad_visual(jugador_str, 44) + " | "
                        else:
                            fila_texto += jugador_str
                            
                    resumen_texto += fila_texto.rstrip() + "\n"
                    
                # Espaciado final entre categorías
                resumen_texto += "\n\n"
                
        st.code(resumen_texto.strip(), language="text")
        st.divider()
    else:
        st.info("ℹ️ Asigna al menos un jugador en las salas de arriba para visualizar y copiar el resumen consolidado.")
        st.divider()

    st.subheader("📱 Mensajes Individuales para WhatsApp / Discord")
    st.info("💡 Despliega la sala correspondiente para copiar el mensaje individual de cada jugador.")

    if len(todos_seleccionados) > 0:
        evento_nombre_str = str(evento_seleccionado).lower() if evento_seleccionado else ""
        es_vigilia = "vigilia" in evento_nombre_str or "rito" in evento_nombre_str

        if es_vigilia:
            contenido_descarga = "⚔️ MENSAJES DE VIGILIA DE ESPADAS / RITO ⚔️\n" + "="*50 + "\n\n"
            nombre_archivo_descarga = f"Mensajes_Vigilia_{datetime.date.today()}.txt"
        else:
            contenido_descarga = "⚔️ MENSAJES DE GUERRA SOMBRÍA ⚔️\n" + "="*50 + "\n\n"
            nombre_archivo_descarga = f"Mensajes_Guerra_{datetime.date.today()}.txt"

        for categoria in estructura_salas:
            cat_nombre = categoria["nombre"]
            for i in range(categoria["cantidad"]):
                num_sala = i + 1
                nombre_sala_key = f"{num_sala} ({cat_nombre})"
                jugadores_sala = selecciones_globales.get(nombre_sala_key, [])
                
                if jugadores_sala:
                    with st.expander(f"Mensajes para SALA {cat_nombre} {num_sala} ({len(jugadores_sala)} jugadores)"):
                        clan_nombre_actual = st.session_state.get('clan_nombre', 'Clan')

                        for jugador in jugadores_sala:
                            st.markdown(f"**Para el jugador: {jugador}**")
                            
                            clase_asignada = datos_jugadores.get(jugador, {}).get('clase', 'Desconocida')
                            habilidad_asignada = habilidades_jugadores.get(jugador, "ROCA")
                            
                            # Plantilla del mensaje según el evento
                            if es_vigilia:
                                mensaje = (
                                    f"Hola *{jugador}* 👋\n\n"
                                    f"Te recuerdo que *hoy tenemos Vigilia de Espadas a las 20:00 hs. server* ⚔️🔥\n\n"
                                    f"Contamos especialmente con tu apoyo en:\n\n"
                                    f"🏛️ *SALA {cat_nombre} {num_sala}*\n"
                                    f"🛡️ *CLASE {clase_asignada}*\n"
                                    f"🪨 *HABILIDAD {habilidad_asignada}*\n\n"
                                    f"Tu participación es muy importante para el equipo y necesitamos que estés preparado para cumplir con esta función. 💪\n\n"
                                    f"¡Muchas gracias por tu compromiso y por darlo todo por el clan! ❤️🔥\n\n"
                                    f"*¡Vamos con toda por la victoria! 🏆🔥*\n\n"
                                    f"Atte.\n"
                                    f"*Admin. {clan_nombre_actual}*"
                                )
                            else:
                                mensaje = (
                                    f"Hola *{jugador}* 👋\n\n"
                                    f"Te recuerdo que *hoy tenemos Guerra a las 19:30 hs. server* ⚔️🔥\n\n"
                                    f"Contamos especialmente con tu apoyo en:\n\n"
                                    f"🏛️ *SALA {cat_nombre} {num_sala}*\n"
                                    f"🛡️ *CLASE {clase_asignada}*\n"
                                    f"🪨 *HABILIDAD {habilidad_asignada}*\n\n"
                                    f"No olvides tomar tus *bendiciones unos minutos antes de que comience la guerra*. 🙏\n\n"
                                    f"Tu participación es muy importante para el equipo y necesitamos que estés preparado para cumplir con esta función. 💪\n\n"
                                    f"¡Muchas gracias por tu compromiso y por darlo todo por el clan! ❤️🔥\n\n"
                                    f"*¡Vamos con toda por la victoria! 🏆🔥*\n\n"
                                    f"Atte.\n"
                                    f"*Admin. {clan_nombre_actual}*"
                                )
                            
                            st.code(mensaje, language="text")

                            contenido_descarga += f"--- Copiar mensaje de: {jugador} ---\n"
                            contenido_descarga += mensaje + "\n\n" + "="*50 + "\n\n"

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
