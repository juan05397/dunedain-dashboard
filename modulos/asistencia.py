import streamlit as st
import sqlite3
import pandas as pd
import re
import os
import sys
import plotly.express as px
from datetime import date
from database import (
    conectar_bd,
    obtener_ciclo_activo,
    obtener_ciclo_cerrado_para_fecha,
    obtener_clases,
    obtener_eventos,
    obtener_roles,
    formatear_fecha_jsd,
    obtener_opciones_fechas_jsd
)
from modulos.armador_salas import (
    SALAS_OFICIALES,
    MAX_JUGADORES_SALA,
    MAX_GRUPOS_SALA,
    normalizar_sala_db,
    validar_grupos_por_sala
)


def construir_resumen_salas_clases(df_resumen, clases_catalogo=None):
    # Reunir clases del catálogo y las presentes en la grilla, excluyendo "Desconocida"
    clases_map = {}
    for fuente in (clases_catalogo or [], df_resumen["Clase"].dropna().tolist() if "Clase" in df_resumen.columns else []):
        for c in fuente:
            c_txt = str(c).strip()
            if not c_txt:
                continue
            c_low = c_txt.lower()
            if c_low in ("desconocida", "nan", "none"):
                continue
            if c_low not in clases_map:
                clases_map[c_low] = c_txt

    clases_ordenadas = sorted(clases_map.values(), key=lambda s: s.lower())

    salas_col = df_resumen["Sala de Guerra"].astype(str).str.strip() if "Sala de Guerra" in df_resumen.columns else pd.Series([], dtype=str)
    clases_col = df_resumen["Clase"].fillna("").astype(str).str.strip().str.lower() if "Clase" in df_resumen.columns else pd.Series([], dtype=str)

    filas = []
    for idx_batalla, sala in enumerate(SALAS_OFICIALES, start=1):
        mask_sala = salas_col == sala
        df_sala = df_resumen[mask_sala]
        cantidad = int(len(df_sala))
        if cantidad > 0:
            reso_prom = int(round(float(pd.to_numeric(df_sala["Resonancia"], errors="coerce").fillna(0).mean())))
            ic_prom = int(round(float(pd.to_numeric(df_sala["IC"], errors="coerce").fillna(0).mean())))
            ipvp_prom = round(float(pd.to_numeric(df_sala["iPVP"], errors="coerce").fillna(0.0).mean()), 3)
        else:
            reso_prom = 0
            ic_prom = 0
            ipvp_prom = 0.0

        fila = {
            "Batalla": idx_batalla,
            "Categoría": sala,
            "Jugadores": cantidad,
            "Resonancia prom.": reso_prom,
            "IC prom.": ic_prom,
            "iPVP prom.": ipvp_prom
        }

        clases_sala_low = clases_col[mask_sala]
        for clase_nombre in clases_ordenadas:
            fila[clase_nombre] = int((clases_sala_low == clase_nombre.lower()).sum())

        filas.append(fila)

    columnas_stats = ["Batalla", "Categoría", "Jugadores", "Resonancia prom.", "IC prom.", "iPVP prom."] + clases_ordenadas
    df_stats_salas = pd.DataFrame(filas, columns=columnas_stats)

    jugadores_asignados = int((salas_col != "No asignado").sum())
    sin_asignar = int((salas_col == "No asignado").sum())

    return df_stats_salas, jugadores_asignados, sin_asignar, clases_ordenadas


@st.cache_data(ttl=60)
def obtener_miembros_asistencia(evento_id, fecha_str, clan_id=None, incluir_inactivos_con_registro=False):
    if clan_id is None:
        try:
            clan_id = st.session_state.get('clan_id', 1)
        except Exception:
            clan_id = 1
    conexion = conectar_bd()
    filtro_estado = "(m.estado = 'Activo' OR a.id IS NOT NULL)" if incluir_inactivos_con_registro else "m.estado = 'Activo'"
    query_miembros = f"""
        SELECT 
            m.id AS miembro_id,
            m.nombre AS Nombre,
            m.clase AS Clase,
            m.resonancia AS Resonancia,
            ROUND((COALESCE(m.armadura, 0) + COALESCE(m.penetracion_armadura, 0) + COALESCE(m.potencia, 0) + COALESCE(m.resistencia, 0)) / 10000.0, 3) AS iPVP,
            m.ic AS IC,
            a.intencion,
            a.sala_asignada,
            a.habilidad,
            a.asistio_realmente
        FROM miembros m
        LEFT JOIN asistencia a ON m.id = a.miembro_id AND a.evento_id = ? AND a.fecha = ? AND COALESCE(a.clan_id, m.clan_id) = ?
        WHERE {filtro_estado} AND m.clan_id = ?
        ORDER BY m.nombre
    """
    df = pd.read_sql_query(query_miembros, conexion, params=(int(evento_id), str(fecha_str), int(clan_id), int(clan_id)))
    conexion.close()
    return df


@st.cache_data(ttl=60)
def obtener_fechas_asistencia_clan(clan_id=None):
    if clan_id is None:
        try:
            clan_id = st.session_state.get('clan_id', 1)
        except Exception:
            clan_id = 1
    conexion = conectar_bd()
    cursor = conexion.cursor()
    cursor.execute(
        "SELECT DISTINCT fecha FROM asistencia WHERE COALESCE(clan_id, 1) = ? ORDER BY fecha DESC",
        (int(clan_id),)
    )
    fechas = [r[0] for r in cursor.fetchall() if r[0] is not None]
    conexion.close()
    return fechas


@st.cache_data(ttl=60)
def obtener_auditoria_asistencia(ciclo_nombre, clan_id=None):
    if clan_id is None:
        try:
            clan_id = st.session_state.get('clan_id', 1)
        except Exception:
            clan_id = 1
    conexion = conectar_bd()
    query_audit = """
        SELECT m.nombre as jugador, m.clase, e.nombre as evento, a.fecha, a.intencion, a.asistio_realmente
        FROM asistencia a
        JOIN miembros m ON a.miembro_id = m.id
        JOIN eventos e ON a.evento_id = e.id
        WHERE a.ciclo = ? AND m.estado = 'Activo' AND m.clan_id = ? AND COALESCE(a.clan_id, m.clan_id) = ?
    """
    df = pd.read_sql_query(query_audit, conexion, params=(ciclo_nombre, int(clan_id), int(clan_id)))
    conexion.close()
    return df


def mostrar():
    st.title("📝 Control Maestro de Asistencia")
    st.markdown(
        "Gestiona las encuestas de WhatsApp, registra la asistencia real en el juego y audita el compromiso del clan.")

    # ==========================================
    # CONTROLES GLOBALES DE EVENTO
    # ==========================================
    try:
        df_eventos = obtener_eventos()
    except Exception:
        df_eventos = pd.DataFrame()

    clan_id_actual = int(st.session_state.get('clan_id', 1))
    ciclo_activo = obtener_ciclo_activo(clan_id_actual)
    if not ciclo_activo:
        st.error("❌ No existe un ciclo inmortal activo en el sistema.")
        st.info("💡 Un administrador debe crear un ciclo inmortal activo para poder gestionar asistencias.")
        return

    ciclo_id = ciclo_activo[0]
    ciclo = f"Ciclo {ciclo_id}"

    col_ev1, col_ev2, col_ev3 = st.columns(3)
    with col_ev1:
        evento_seleccionado = st.selectbox(
            "Evento a gestionar:", df_eventos['nombre'] if not df_eventos.empty else ["Sin eventos"])
    with col_ev2:
        try:
            fechas_hist_clan = obtener_fechas_asistencia_clan(clan_id_actual)
        except Exception:
            fechas_hist_clan = []
        fechas_jsd, idx_jsd = obtener_opciones_fechas_jsd(fechas_extra=fechas_hist_clan)
        fecha_evento = st.selectbox(
            "Fecha del Evento:",
            options=fechas_jsd,
            index=idx_jsd,
            format_func=formatear_fecha_jsd,
            key="asistencia_fecha_evento_jsd"
        )
    with col_ev3:
        st.text_input("Ciclo Activo:", value=f"Ciclo {ciclo_id} (Desde: {ciclo_activo[1]})", disabled=True)

    if df_eventos.empty:
        st.warning("⚠️ No hay eventos creados en la base de datos.")
        return

    evento_id = df_eventos[df_eventos['nombre']
                           == evento_seleccionado]['id'].values[0]

    st.divider()

    # ==========================================
    # PESTAÑAS DEL FLUJO DE TRABAJO
    # ==========================================
    tab_carga, tab_auditoria = st.tabs([
        "📋 Carga de Asistencia y Salas",
        "📊 Auditoría de Asistencia"
    ])

    # Mapeo de intenciones para compatibilidad con el módulo de auditoría
    db_to_ui_intencion = {
        'Sí puedo': 'SÍ PUEDO',
        'No puedo': 'NO PUEDO',
        'No aseguro': 'NO ASEGURO',
        'No votó': 'NO VOTO'
    }

    ui_to_db_intencion = {
        'SÍ PUEDO': 'Sí puedo',
        'NO PUEDO': 'No puedo',
        'NO ASEGURO': 'No aseguro',
        'NO VOTO': 'No votó'
    }

    # --- TAB 1: CARGA DE ASISTENCIA Y SALAS ---
    with tab_carga:
        st.subheader("Planilla de Control de Asistencia y Distribución de Salas")

        # Verificar si la fecha seleccionada corresponde a un ciclo cerrado (modo solo consulta)
        try:
            ciclo_cerrado_info = obtener_ciclo_cerrado_para_fecha(str(fecha_evento), int(evento_id), clan_id_actual)
        except Exception as e:
            st.error(f"Error al verificar el estado del ciclo para esta fecha: {e}")
            ciclo_cerrado_info = None
        es_solo_consulta = ciclo_cerrado_info is not None

        if es_solo_consulta:
            st.warning(
                f"🔒 **Modo Solo Consulta:** La fecha seleccionada corresponde a un ciclo cerrado (**{ciclo_cerrado_info}**). Los datos solo se pueden visualizar y no admiten cambios."
            )
        else:
            st.info("💡 Haz doble clic sobre 'Intención de Voto', 'Sala de Guerra', 'Rol' o 'Asistencia Real' para editar los campos. La columna 'iPVP' se calcula automáticamente.")

        # Cargar roles dinámicos desde la base de datos
        try:
            df_roles = obtener_roles()
            roles_bd = df_roles["nombre"].dropna().astype(str).tolist() if not df_roles.empty else []
        except Exception as e:
            st.error(f"Error al cargar los roles: {e}")
            roles_bd = []

        if not es_solo_consulta and not roles_bd:
            st.info("ℹ️ Aún no hay roles creados. Un administrador puede agregarlos en el módulo **🎭 Administrar Roles**.")

        # Obtener los datos actuales de los miembros y cruzar con su asistencia
        try:
            df_miembros = obtener_miembros_asistencia(
                int(evento_id),
                str(fecha_evento),
                clan_id_actual,
                incluir_inactivos_con_registro=es_solo_consulta
            )
        except Exception as e:
            st.error(f"Error al obtener los miembros: {e}")
            df_miembros = pd.DataFrame()

        if not df_miembros.empty:
            # Mapear valores de base de datos a UI
            df_miembros["iPVP"] = pd.to_numeric(df_miembros["iPVP"], errors="coerce").fillna(0.0).round(3)
            df_miembros["IC"] = pd.to_numeric(df_miembros["IC"], errors="coerce").fillna(0).astype(int)
            df_miembros["Intención de Voto"] = df_miembros["intencion"].map(db_to_ui_intencion).fillna("NO VOTO")
            df_miembros["Sala de Guerra"] = df_miembros["sala_asignada"].apply(lambda x: normalizar_sala_db(x) if pd.notna(x) and x else "No asignado")
            df_miembros["Rol"] = df_miembros["habilidad"].apply(
                lambda x: str(x).strip() if pd.notna(x) and str(x).strip() != "" else "Seleccione"
            )
            df_miembros["Asistencia Real"] = df_miembros["asistio_realmente"].apply(lambda x: True if x == 1 else False)

            # Construir opciones de Sala de Guerra preservando valores históricos si existen
            opciones_sala = ["No asignado"] + SALAS_OFICIALES
            for val_sala_hist in df_miembros["Sala de Guerra"].unique():
                if val_sala_hist not in opciones_sala:
                    opciones_sala.append(val_sala_hist)

            # Construir opciones de Rol preservando valores históricos de la fecha consultada
            opciones_rol = ["Seleccione"] + roles_bd
            for val_hist in df_miembros["Rol"].unique():
                if val_hist not in opciones_rol:
                    opciones_rol.append(val_hist)

            # Dropear columnas temporales de BD
            df_miembros = df_miembros.drop(columns=["intencion", "sala_asignada", "habilidad", "asistio_realmente"])

            # Asegurar el orden de las columnas
            df_miembros = df_miembros[[
                "miembro_id", "Nombre", "Clase", "Resonancia", "iPVP", "IC",
                "Intención de Voto", "Sala de Guerra", "Rol", "Asistencia Real"
            ]]

            # Ajustar la numeración de los registros iniciando desde 1 y agregar la columna "Num Activo"
            df_miembros.insert(0, "Num Activo", range(1, len(df_miembros) + 1))

            contexto_grilla = f"{clan_id_actual}_{int(evento_id)}_{str(fecha_evento)}"
            if not es_solo_consulta:
                if (
                    st.session_state.get("asistencia_override_ctx") == contexto_grilla
                    and "asistencia_df_override" in st.session_state
                ):
                    df_base_editor = st.session_state["asistencia_df_override"].copy()
                    for val_sala_ov in df_base_editor["Sala de Guerra"].unique():
                        if val_sala_ov not in opciones_sala:
                            opciones_sala.append(val_sala_ov)
                    for val_rol_ov in df_base_editor["Rol"].unique():
                        if val_rol_ov not in opciones_rol:
                            opciones_rol.append(val_rol_ov)
                else:
                    st.session_state.pop("asistencia_df_override", None)
                    st.session_state.pop("asistencia_override_ctx", None)
                    df_base_editor = df_miembros

            config_columnas = {
                "miembro_id": None,  # Oculta la columna del ID de miembro
                "Num Activo": st.column_config.NumberColumn("Num Activo", disabled=True, format="%d"),
                "Nombre": st.column_config.TextColumn("Nombre / Jugador", disabled=True),
                "Clase": st.column_config.TextColumn("Clase", disabled=True),
                "Resonancia": st.column_config.NumberColumn("Resonancia", disabled=True, format="%d"),
                "iPVP": st.column_config.NumberColumn("iPVP", disabled=True, format="%.3f"),
                "IC": st.column_config.NumberColumn("IC", disabled=True, format="%d"),
                "Intención de Voto": st.column_config.SelectboxColumn(
                    "Intención de Voto",
                    options=["NO VOTO", "SÍ PUEDO", "NO PUEDO", "NO ASEGURO"],
                    required=True
                ),
                "Sala de Guerra": st.column_config.SelectboxColumn(
                    "Sala de Guerra",
                    options=opciones_sala,
                    required=True
                ),
                "Rol": st.column_config.SelectboxColumn(
                    "Rol",
                    options=opciones_rol,
                    required=True
                ),
                "Asistencia Real": st.column_config.CheckboxColumn("Asistencia Real", default=False)
            }

            if es_solo_consulta:
                st.dataframe(
                    df_miembros,
                    column_config=config_columnas,
                    use_container_width=True,
                    hide_index=True
                )
                df_resumen = df_miembros
            else:
                editor_ver = st.session_state.get("asistencia_editor_version", 0)
                df_editado = st.data_editor(
                    df_base_editor,
                    column_config=config_columnas,
                    disabled=["Num Activo", "Nombre", "Clase", "Resonancia", "iPVP", "IC"],
                    use_container_width=True,
                    hide_index=True,
                    key=f"editor_asistencia_salas_grid_{contexto_grilla}_v{editor_ver}"
                )
                df_resumen = df_editado

            # --- CONTADOR DE VOTOS EN TIEMPO REAL ---
            if df_resumen is not None and not df_resumen.empty:
                st.write("")
                st.markdown("##### 📊 Resumen de Respuestas y Asistencia en Tiempo Real")

                votos = df_resumen["Intención de Voto"].value_counts()
                si_puedo = int(votos.get("SÍ PUEDO", 0))
                no_puedo = int(votos.get("NO PUEDO", 0))
                no_aseguro = int(votos.get("NO ASEGURO", 0))
                no_voto = int(votos.get("NO VOTO", 0))
                asistencia_real = int(df_resumen["Asistencia Real"].sum())

                col_v1, col_v2, col_v3, col_v4, col_v5 = st.columns(5)
                with col_v1:
                    st.metric("🟢 SÍ PUEDO", si_puedo)
                with col_v2:
                    st.metric("🟡 NO ASEGURO", no_aseguro)
                with col_v3:
                    st.metric("🔴 NO PUEDO", no_puedo)
                with col_v4:
                    st.metric("⚪ NO VOTO", no_voto)
                with col_v5:
                    st.metric("✅ ASISTIERON", asistencia_real)

                st.write("")
                st.markdown("##### ⚔️ Distribución de Salas y Clases en Tiempo Real")

                try:
                    df_clases_cat = obtener_clases()
                    clases_catalogo = df_clases_cat["nombre"].dropna().astype(str).tolist() if not df_clases_cat.empty else []
                except Exception:
                    clases_catalogo = []

                df_stats_salas, jugadores_asignados, sin_asignar, clases_ordenadas = construir_resumen_salas_clases(
                    df_resumen,
                    clases_catalogo
                )

                cols_salas_kpi = st.columns(6)
                with cols_salas_kpi[0]:
                    st.metric("✅ Jugadores asignados", jugadores_asignados)
                with cols_salas_kpi[1]:
                    st.metric("⚪ Sin asignar", sin_asignar)

                for i_s, sala_nom in enumerate(SALAS_OFICIALES):
                    cant_s = int(df_stats_salas.loc[df_stats_salas["Categoría"] == sala_nom, "Jugadores"].iloc[0])
                    if cant_s > MAX_JUGADORES_SALA:
                        delta_txt = f"Excedida (+{cant_s - MAX_JUGADORES_SALA})"
                        delta_col = "inverse"
                    elif cant_s == MAX_JUGADORES_SALA:
                        delta_txt = "Completa"
                        delta_col = "normal"
                    else:
                        delta_txt = f"{MAX_JUGADORES_SALA - cant_s} libres"
                        delta_col = "off"
                    with cols_salas_kpi[i_s + 2]:
                        st.metric(
                            f"🏛️ {sala_nom}",
                            f"{cant_s} / {MAX_JUGADORES_SALA}",
                            delta=delta_txt,
                            delta_color=delta_col
                        )

                def _estilo_jugadores(val):
                    try:
                        n = int(val)
                    except Exception:
                        return ""
                    if n > MAX_JUGADORES_SALA:
                        return "background-color: #f8d7da; color: #721c24; font-weight: bold;"
                    if n == MAX_JUGADORES_SALA:
                        return "background-color: #d4edda; color: #155724; font-weight: bold;"
                    if n == 0:
                        return "color: #7f8c8d;"
                    return "font-weight: bold;"

                def _estilo_clase(val):
                    try:
                        n = int(val)
                    except Exception:
                        return ""
                    if n > 0:
                        return "background-color: rgba(212, 175, 55, 0.18); font-weight: bold;"
                    return "color: #7f8c8d;"

                styler_stats = df_stats_salas.style.map(_estilo_jugadores, subset=["Jugadores"])
                if clases_ordenadas:
                    styler_stats = styler_stats.map(_estilo_clase, subset=clases_ordenadas)
                styler_stats = styler_stats.format({
                    "Resonancia prom.": "{:,.0f}",
                    "IC prom.": "{:,.0f}",
                    "iPVP prom.": "{:.3f}"
                })

                st.dataframe(
                    styler_stats,
                    use_container_width=True,
                    hide_index=True
                )

                grupos_excedidos_rt, grupos_fuera_rango_rt, roles_sin_numero_rt = validar_grupos_por_sala(df_resumen)
                if grupos_excedidos_rt:
                    st.error(
                        "🚫 **Cupo de grupo excedido:**\n\n"
                        + "\n".join([
                            f"- **{sala} — Grupo {g}**: tiene {cant} jugadores asignados (máximo {cap})"
                            for sala, g, cant, cap in grupos_excedidos_rt
                        ])
                    )
                if grupos_fuera_rango_rt:
                    st.error(
                        f"🚫 **Roles con grupo fuera de rango** (máximo Grupo {MAX_GRUPOS_SALA}): "
                        + ", ".join([f"{nom} ({sala}: {rol})" for sala, nom, rol, _ in grupos_fuera_rango_rt])
                    )
                if roles_sin_numero_rt:
                    st.warning(
                        "⚠️ **Roles sin número de grupo al final:** "
                        + ", ".join([f"{nom} ({sala}: {rol})" for sala, nom, rol in roles_sin_numero_rt])
                    )

                st.write("")

            # Botón de guardar (oculto en modo solo consulta)
            if not es_solo_consulta and st.button("💾 Actualizar y Guardar Asistencia y Salas", type="primary", use_container_width=True):
                # 1. Validación de Salas: máximo 25 jugadores por sala (excluyendo "No asignado")
                room_counts = df_editado[df_editado["Sala de Guerra"] != "No asignado"]["Sala de Guerra"].value_counts()
                exceeded_rooms = []
                for room, count in room_counts.items():
                    if count > MAX_JUGADORES_SALA:
                        exceeded_rooms.append(f"**{room}** (tiene {count} jugadores asignados, máximo {MAX_JUGADORES_SALA})")

                # 2. Validación de Rol: obligatorio si tiene Sala asignada
                missing_roles = df_editado[(df_editado["Sala de Guerra"] != "No asignado") & (df_editado["Rol"] == "Seleccione")]["Nombre"].tolist()

                # 3. Validación de grupos según el número final del Rol
                grupos_excedidos, grupos_fuera_rango, roles_sin_numero = validar_grupos_por_sala(df_editado)

                if exceeded_rooms:
                    st.error(f"🚫 **El guardado se ha bloqueado porque las siguientes salas superan el límite de {MAX_JUGADORES_SALA} jugadores:**\n\n" + "\n".join([f"- {r}" for r in exceeded_rooms]))
                elif missing_roles:
                    st.error("🚫 Guardado bloqueado: Los siguientes jugadores tienen Sala asignada pero falta su Rol:\n" + ", ".join(missing_roles))
                elif grupos_fuera_rango:
                    st.error(
                        f"🚫 **Guardado bloqueado: los siguientes jugadores tienen un rol con grupo mayor a Grupo {MAX_GRUPOS_SALA}:**\n"
                        + ", ".join([f"{nom} ({sala}: {rol})" for sala, nom, rol, _ in grupos_fuera_rango])
                    )
                elif grupos_excedidos:
                    st.error(
                        "🚫 **El guardado se ha bloqueado porque los siguientes grupos superan el cupo máximo:**\n\n"
                        + "\n".join([
                            f"- **{sala} — Grupo {g}**: tiene {cant} jugadores asignados (máximo {cap})"
                            for sala, g, cant, cap in grupos_excedidos
                        ])
                    )
                else:
                    try:
                        conexion_save = conectar_bd()
                        cursor_save = conexion_save.cursor()

                        # Paso A: Precálculo de Inasistencias en Bloque
                        cursor_save.execute(
                            "SELECT miembro_id, COUNT(*) FROM asistencia WHERE ciclo = ? AND COALESCE(clan_id, 1) = ? AND asistio_realmente = 0 AND (evento_id != ? OR fecha != ?) GROUP BY miembro_id",
                            (ciclo, clan_id_actual, int(evento_id), str(fecha_evento))
                        )
                        dict_inasistencias = {row[0]: row[1] for row in cursor_save.fetchall()}

                        # Paso B: Precálculo de Registros Existentes
                        cursor_save.execute(
                            "SELECT miembro_id, id FROM asistencia WHERE evento_id = ? AND ciclo = ? AND fecha = ? AND COALESCE(clan_id, 1) = ?",
                            (int(evento_id), ciclo, str(fecha_evento), clan_id_actual)
                        )
                        dict_existentes = {row[0]: row[1] for row in cursor_save.fetchall()}

                        warnings_list = []
                        if roles_sin_numero:
                            warnings_list.append(
                                "⚠️ **Roles sin número de grupo al final:** "
                                + ", ".join([f"{nom} ({sala}: {rol})" for sala, nom, rol in roles_sin_numero])
                            )
                        datos_insert = []
                        datos_update = []

                        # Paso C: Preparación en Memoria
                        for index, row in df_editado.iterrows():
                            miembro_id = int(row['miembro_id'])
                            jugador = row['Nombre']
                            intencion_ui = row['Intención de Voto']
                            sala_ui = row['Sala de Guerra']
                            rol_ui = row['Rol']
                            asistencia_ui = row['Asistencia Real']

                            # Mapear de regreso a formato de base de datos
                            intencion_db = ui_to_db_intencion.get(intencion_ui, 'No votó')
                            sala_db = sala_ui
                            habilidad_db = rol_ui
                            asistio_realmente_db = 1 if asistencia_ui else 0

                            # Si no asistió, verificar cuántas inasistencias acumuladas posee en el ciclo activo
                            if not asistencia_ui:
                                inasistencias_previas = dict_inasistencias.get(miembro_id, 0)
                                total_inasistencias = inasistencias_previas + 1
                                if total_inasistencias >= 3:
                                    warnings_list.append(f"⚠️ **{jugador}** acumula **{total_inasistencias}** inasistencias en el ciclo activo.")

                            # Clasificar registro
                            id_asistencia = dict_existentes.get(miembro_id)
                            if id_asistencia is not None:
                                datos_update.append((intencion_db, sala_db, habilidad_db, asistio_realmente_db, id_asistencia))
                            else:
                                datos_insert.append((miembro_id, int(evento_id), ciclo, str(fecha_evento), intencion_db, sala_db, habilidad_db, asistio_realmente_db, clan_id_actual))

                        # Paso D: Ejecución Bulk
                        if datos_update:
                            cursor_save.executemany(
                                """UPDATE asistencia 
                                   SET intencion=?, sala_asignada=?, habilidad=?, asistio_realmente=? 
                                   WHERE id=?""",
                                datos_update
                            )
                        if datos_insert:
                            cursor_save.executemany(
                                """INSERT INTO asistencia 
                                   (miembro_id, evento_id, ciclo, fecha, estado_asistencia, intencion, sala_asignada, habilidad, asistio_realmente, clan_id) 
                                   VALUES (?, ?, ?, ?, 'Procesado', ?, ?, ?, ?, ?)""",
                                datos_insert
                            )

                        conexion_save.commit()
                        conexion_save.close()
                        st.cache_data.clear()
                        st.session_state.pop("asistencia_df_override", None)
                        st.session_state.pop("asistencia_override_ctx", None)
                        st.session_state["asistencia_editor_version"] = st.session_state.get("asistencia_editor_version", 0) + 1

                        st.success("✅ Asistencia y distribución de salas guardadas con éxito.")

                        # Disparar alertas de inasistencia acumuladas (si existen)
                        if warnings_list:
                            for warn_msg in warnings_list:
                                st.warning(warn_msg)

                        st.rerun()
                    except Exception as e:
                        st.error(f"Error técnico al guardar los datos: {e}")

            if not es_solo_consulta and st.button("Voto Masivo", use_container_width=True):
                df_voto_masivo = df_editado.copy()
                df_voto_masivo["Intención de Voto"] = "SÍ PUEDO"
                st.session_state["asistencia_df_override"] = df_voto_masivo
                st.session_state["asistencia_override_ctx"] = contexto_grilla
                st.session_state["asistencia_editor_version"] = st.session_state.get("asistencia_editor_version", 0) + 1
                st.rerun()
        else:
            st.warning("No hay miembros activos registrados en la base de datos.")

    # --- TAB 2: AUDITORÍA ---
    with tab_auditoria:
        st.subheader("Reporte de Cumplimiento Histórico (Ciclo Activo)")
        st.markdown(
            "Visualiza la sábana de asistencia de estilo Excel, análisis de brecha de confirmaciones y KPIs del ciclo.")

        try:
            df_audit = obtener_auditoria_asistencia(ciclo)
        except Exception as e:
            st.error(f"Ocurrió un error al consultar los datos de la base de datos: {e}")
            df_audit = pd.DataFrame()

        # 3. Prevención de Errores (DataFrames Vacíos)
        if df_audit.empty:
            st.info("No hay datos de asistencia para mostrar en este ciclo.")
        else:
            # 2. Panel de KPIs y Estadísticas
            total_eventos = df_audit['fecha'].nunique()
            
            # Promedio de Asistencia General por evento
            asist_por_evento = df_audit.groupby('fecha')['asistio_realmente'].sum()
            total_jugadores_por_evento = df_audit.groupby('fecha')['jugador'].count()
            promedio_asistencia = round((asist_por_evento / total_jugadores_por_evento).mean() * 100, 1) if total_eventos > 0 else 0.0
            
            # Tasa de Cumplimiento (% de veces que los que votaron "Sí puedo" realmente asistieron)
            df_si_puedo = df_audit[df_audit['intencion'] == 'Sí puedo']
            if not df_si_puedo.empty:
                tasa_cumplimiento = round((df_si_puedo['asistio_realmente'].sum() / len(df_si_puedo)) * 100, 1)
            else:
                tasa_cumplimiento = 0.0

            col_kpi1, col_kpi2, col_kpi3 = st.columns(3)
            col_kpi1.metric("📅 Eventos Realizados", total_eventos)
            col_kpi2.metric("⚔️ Promedio Asistencia Real", f"{promedio_asistencia}%")
            col_kpi3.metric("🎯 Tasa de Cumplimiento", f"{tasa_cumplimiento}%")

            st.write("")
            st.divider()
            
            # 3. Gráficos de Análisis de Brecha (Voto vs. Realidad)
            st.subheader("📈 Análisis de Brecha (Voto vs. Realidad)")
            st.markdown("Comparación temporal del total de confirmaciones (WhatsApp) frente a la asistencia real en juego.")
            
            df_brecha = df_audit.groupby('fecha').agg(
                Confirmaron_Si=('intencion', lambda x: (x == 'Sí puedo').sum()),
                Asistieron_Realmente=('asistio_realmente', 'sum')
            ).reset_index()
            
            # Ordenar cronológicamente
            df_brecha = df_brecha.sort_values('fecha')
            
            # Crear un dataframe listo para graficar con nombres de columna amigables
            df_chart = df_brecha.rename(columns={
                'Confirmaron_Si': 'Votaron "Sí puedo" (WhatsApp)',
                'Asistieron_Realmente': 'Asistieron Realmente (In-Game)'
            })
            
            # Reestructurar el DataFrame para que sea compatible con barras agrupadas de Plotly
            df_melted = pd.melt(
                df_chart,
                id_vars=['fecha'],
                value_vars=['Votaron "Sí puedo" (WhatsApp)', 'Asistieron Realmente (In-Game)'],
                var_name='Categoría',
                value_name='Cantidad'
            )
            
            # Crear gráfico de barras agrupadas interactivo usando Plotly
            fig = px.bar(
                df_melted,
                x='fecha',
                y='Cantidad',
                color='Categoría',
                barmode='group',
                color_discrete_map={
                    'Votaron "Sí puedo" (WhatsApp)': '#1f77b4',  # azul contrastante
                    'Asistieron Realmente (In-Game)': '#2ca02c'   # verde contrastante
                },
                labels={'fecha': 'Fecha', 'Cantidad': 'Cantidad de Jugadores'},
                title='Votos ("Sí puedo") vs. Asistencia Real'
            )
            
            # Ajustar margen y leyenda
            fig.update_layout(
                margin=dict(l=20, r=20, t=40, b=20),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
            )
            
            st.plotly_chart(fig, use_container_width=True)

            st.write("")
            st.divider()

            # 4. Tabla Dinámica Estilo Excel (Sábana de Asistencia)
            st.subheader("📊 Sábana de Asistencia Matricial")
            st.markdown("Matriz histórica de celdas cruzando intenciones y asistencia real para cada fecha.")
            
            # Función lambda para evaluar el cruce de celdas
            def determinar_indicador(row):
                voto = row['intencion']
                fue = row['asistio_realmente']
                
                if fue == 1:
                    if voto in ['No votó', None, '']:
                        return "👻 Fantasma"
                    else:
                        return "✅ OK"
                else:
                    if voto == 'Sí puedo':
                        return "🚨 INFRACCIÓN"
                    elif voto == 'No puedo':
                        return "⚪ Justificado"
                    elif voto == 'No aseguro':
                        return "🟠 Duda"
                    else:
                        return "❌ Ausente"

            df_audit['indicador'] = df_audit.apply(determinar_indicador, axis=1)
            
            # Generar la tabla dinámica pivotada
            df_pivot = pd.pivot_table(
                df_audit,
                index=['jugador', 'clase'],
                columns='fecha',
                values='indicador',
                aggfunc=lambda x: x.iloc[0] if len(x) > 0 else "❌ Ausente"
            )
            
            # Completar registros nulos
            df_pivot = df_pivot.fillna("❌ Ausente")
            
            # Calcular columnas acumulativas
            df_pivot['Contar Asistencia'] = df_pivot.isin(['✅ OK', '👻 Fantasma']).sum(axis=1)
            df_pivot['Contar Infracción'] = (df_pivot == '🚨 INFRACCIÓN').sum(axis=1)
            df_pivot['Contar Ausente'] = (df_pivot == '❌ Ausente').sum(axis=1)
            
            # Renombrar índices para presentación visual limpia
            df_pivot_visual = df_pivot.rename_axis(index={'jugador': 'Jugador', 'clase': 'Clase'})
            
            # Mostrar st.dataframe con las columnas totalizadoras resaltadas
            st.dataframe(
                df_pivot_visual.style.map(
                    lambda x: 'background-color: #d4edda; color: #155724; font-weight: bold;', subset=['Contar Asistencia']
                ).map(
                    lambda x: 'background-color: #f8d7da; color: #721c24; font-weight: bold;', subset=['Contar Infracción']
                ).map(
                    lambda x: 'background-color: #e2e3e5; color: #383d41; font-weight: bold;', subset=['Contar Ausente']
                ),
                use_container_width=True
            )

            # Leyenda explicativa de los estados de asistencia
            st.markdown(
                """
                **Leyenda de Estados:**
                *   **✅ OK**: Asistió al evento.
                *   **👻 Fantasma**: Asistió sin votar en WhatsApp.
                *   **🚨 INFRACCIÓN**: Votó "Sí puedo" pero NO asistió.
                *   **⚪ Justificado**: Votó "No puedo" y no asistió.
                *   **🟠 Duda**: Votó "No aseguro" y no asistió.
                *   **❌ Ausente**: No votó y no asistió.
                """
            )

            # 5. Funcionalidad de Exportación compatible con Excel (BOM utf-8-sig)
            csv_data = df_pivot_visual.to_csv(index=True).encode('utf-8-sig')
            
            st.download_button(
                label="📥 Descargar Sábana de Asistencia (CSV)",
                data=csv_data,
                file_name=f"sabana_asistencia_{ciclo.replace(' ', '_').lower()}.csv",
                mime="text/csv",
                use_container_width=True
            )
