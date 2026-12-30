import streamlit as st
import sqlite3
import pandas as pd
from datetime import date
from database import (
    conectar_bd,
    OPCIONES_TELEFONO,
    parsear_telefono,
    obtener_roster_activos,
    obtener_clases,
    obtener_clanes,
    rotar_miembro_clan,
    formatear_fecha_jsd,
    obtener_opciones_fechas_jsd
)


def normalizar_clase(nombre_clase, clases_db=None):
    if not nombre_clase:
        return "Desconocida"
    clase_limpia = nombre_clase.strip()
    clase_lower = clase_limpia.lower()
    mapeo_alias = {
        "cruzado": "Guerrero Divino",
        "mago": "Arcanista",
        "caballero de sangre": "Caballero Sangriento",
        "tempestad": "Tempestario"
    }
    if clase_lower in mapeo_alias:
        return mapeo_alias[clase_lower]
    if clases_db is None:
        try:
            clases_db = obtener_clases()['nombre'].tolist()
        except:
            clases_db = ["Bárbaro", "Guerrero Divino", "Cazador de Demonios", "Monje", "Nigromante",
                         "Arcanista", "Caballero Sangriento", "Tempestario", "Druida", "Brujo", "Desconocida"]
    for c in clases_db:
        if c.lower() == clase_lower:
            return c
    return "Desconocida"


def mostrar():
    st.title("📥 Ingreso / 📤 Egreso del Clan")

    # 1. Control de Permisos Dinámico
    es_admin = st.session_state.get('rol') in ('admin', 'superadmin')

    nombres_pestanas = [
        "🆕 Ingreso Individual",
        "❌ Egreso Individual",
        "🔍 Buscar y Modificar",
        "🔄 Rotación de Clan"
    ]
    if es_admin:
        nombres_pestanas.extend(
            ["📥 Ingreso Masivo (CSV)", "💥 Egreso Masivo", "🔄 Cambio de Clase Masiva"]
        )

    pestanas = st.tabs(nombres_pestanas)

    tab_alta = pestanas[0]
    tab_baja = pestanas[1]
    tab_modificar = pestanas[2]
    tab_rotacion = pestanas[3]

    if es_admin:
        tab_alta_masiva = pestanas[4]
        tab_baja_masiva = pestanas[5]
        tab_cambio_clase_masiva = pestanas[6]

    # ==========================================
    # PESTAÑA 1: ALTA INDIVIDUAL
    # ==========================================
    with tab_alta:
        st.subheader("Formulario de Registro de Miembro")
        nombre_nuevo = st.text_input("Nombre del Personaje (Nick):").strip()

        if nombre_nuevo:
            veto_definitivo, advertencia_parcial, motivo_previo, miembro_bd = False, False, "", None
            try:
                conexion = conectar_bd()
                cursor = conexion.cursor()
                cursor.execute(
                    "SELECT id, estado, clan_id FROM miembros WHERE LOWER(nombre) = LOWER(?)", (nombre_nuevo,))
                miembro_bd = cursor.fetchone()
                cursor.execute('''SELECT t.nombre, s.motivo FROM sanciones s 
                                JOIN tipos_sancion t ON s.tipo_sancion_id = t.id
                                JOIN miembros m ON s.miembro_id = m.id
                                WHERE LOWER(m.nombre) = LOWER(?) ORDER BY s.id DESC LIMIT 1''', (nombre_nuevo,))
                sancion = cursor.fetchone()
                conexion.close()

                if sancion:
                    if sancion[0] == 'Definitiva':
                        veto_definitivo, motivo_previo = True, sancion[
                            1] if sancion[1] else "No especificado."
                    elif sancion[0] == 'Parcial':
                        advertencia_parcial, motivo_previo = True, sancion[
                            1] if sancion[1] else "No especificado."
            except Exception:
                st.error("Error al consultar antecedentes.")

            clan_actual_id_check = int(st.session_state.get('clan_id', 1))
            if miembro_bd and miembro_bd[1] == 'Activo' and (len(miembro_bd) > 2 and miembro_bd[2] == clan_actual_id_check):
                st.info(
                    f"ℹ️ El jugador **{nombre_nuevo}** ya es un miembro **ACTIVO** de este clan.")
            elif veto_definitivo:
                st.error(
                    f"🚫 **REGISTRO BLOQUEADO:** Vetado definitivamente. Motivo: {motivo_previo}")
            else:
                desea_baja_inmediata = False
                if advertencia_parcial:
                    st.warning(
                        f"⚠️ **ALERTA DE REINCIDENCIA:** Tiene una advertencia parcial previa. Motivo: {motivo_previo}")
                    desea_baja_inmediata = st.checkbox(
                        "🚨 ¿Desea aplicar el veto definitivo en lugar de admitirlo?")
                    if desea_baja_inmediata:
                        motivo_baja = st.text_area(
                            "Motivo de la expulsión:", value=f"Acumulación de advertencias. Falta previa: {motivo_previo}")
                        if st.button("❌ Confirmar Expulsión"):
                            try:
                                conexion_write = conectar_bd()
                                cursor_write = conexion_write.cursor()
                                usuario_actual = st.session_state.get(
                                    'usuario', 'Desconocido')
                                if miembro_bd:
                                    cursor_write.execute("UPDATE miembros SET estado='Expulsado', fecha_baja=?, motivo_baja=?, baja_realizada_por=? WHERE id=?", (
                                        str(date.today()), motivo_baja, usuario_actual, miembro_bd[0]))
                                    cursor_write.execute("INSERT INTO sanciones (miembro_id, tipo_sancion_id, motivo, fecha) VALUES (?, 2, ?, ?)", (
                                        miembro_bd[0], motivo_baja, str(date.today())))
                                else:
                                    cursor_write.execute(
                                        "INSERT INTO miembros (nombre, estado, clase, resonancia, ic, fecha_baja, motivo_baja, baja_realizada_por) VALUES (?, 'Expulsado', 'Desconocida', 0, 0, ?, ?, ?)", (
                                            nombre_nuevo, str(date.today()), motivo_baja, usuario_actual))
                                    nuevo_id = cursor_write.lastrowid
                                    cursor_write.execute("INSERT INTO sanciones (miembro_id, tipo_sancion_id, motivo, fecha) VALUES (?, 2, ?, ?)", (
                                        nuevo_id, motivo_baja, str(date.today())))
                                conexion_write.commit()
                                conexion_write.close()
                                st.cache_data.clear()
                                st.success(
                                    "🚫 ¡Jugador vetado definitivamente!")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error: {e}")

                if not desea_baja_inmediata:
                    try:
                        lista_clases = obtener_clases()['nombre'].tolist()
                    except:
                        lista_clases = ["Bárbaro", "Guerrero Divino", "Cazador de Demonios", "Monje", "Nigromante",
                                        "Arcanista", "Caballero Sangriento", "Tempestario", "Druida", "Brujo", "Desconocida"]

                    with st.form("form_alta_normal"):
                        clase_nueva = st.selectbox("Clase:", lista_clases)
                        col_a, col_b = st.columns(2)
                        with col_a:
                            reso_nueva = st.number_input(
                                "Resonancia:", min_value=0, step=50)
                            st.write("Teléfono de Contacto:")
                            col_prefijo, col_numero = st.columns([1.2, 3])
                            with col_prefijo:
                                prefijo_nuevo = st.selectbox(
                                    "Prefijo",
                                    OPCIONES_TELEFONO,
                                    label_visibility="collapsed",
                                    key="alta_prefijo"
                                )
                            with col_numero:
                                numero_nuevo = st.text_input(
                                    "Número local",
                                    label_visibility="collapsed",
                                    key="alta_numero"
                                ).strip()
                            telefono_nuevo = f"{prefijo_nuevo} {numero_nuevo}".strip() if numero_nuevo else ""
                        with col_b:
                            ic_nuevo = st.number_input(
                                "Índice de Combate (IC):", min_value=0, step=10)
                            fechas_jsd_alta, idx_jsd_alta = obtener_opciones_fechas_jsd()
                            fecha_ingreso = st.selectbox(
                                "Fecha de Ingreso:",
                                options=fechas_jsd_alta,
                                index=idx_jsd_alta,
                                format_func=formatear_fecha_jsd,
                                key="alta_fecha_ingreso_jsd"
                            )

                        check_wa = st.checkbox("¿Está en WhatsApp?")
                        check_disc = st.checkbox("¿Está en Discord?")
                        ex_clan_nuevo = st.text_input("Ex Clan", value="").strip()

                        st.markdown("##### Atributos Secundarios (Opcionales)")
                        col_s1, col_s2 = st.columns(2)
                        with col_s1:
                            armadura_nueva = st.number_input("Armadura:", min_value=0, step=10, value=0)
                            potencia_nueva = st.number_input("Potencia:", min_value=0, step=10, value=0)
                        with col_s2:
                            pen_armadura_nueva = st.number_input("Penetración de Armadura:", min_value=0, step=10, value=0)
                            resistencia_nueva = st.number_input("Resistencia:", min_value=0, step=10, value=0)

                        btn_alta = st.form_submit_button("💾 Guardar Miembro")

                        if btn_alta:
                            try:
                                conexion_write = conectar_bd()
                                cursor_write = conexion_write.cursor()
                                usuario_actual = st.session_state.get(
                                    'usuario', 'Desconocido')
                                clase_nueva_norm = normalizar_clase(
                                    clase_nueva)
                                clan_actual_id = int(st.session_state.get('clan_id', 1))
                                if miembro_bd:
                                    cursor_write.execute(
                                        "UPDATE miembros SET clase=?, resonancia=?, ic=?, armadura=?, penetracion_armadura=?, potencia=?, resistencia=?, telefono=?, usa_discord=?, usa_whatsapp=?, fecha_ingreso=?, estado='Activo', fecha_baja=NULL, alta_realizada_por=?, ex_clan=?, clan_id=? WHERE id=?",
                                        (clase_nueva_norm, reso_nueva, ic_nuevo, armadura_nueva, pen_armadura_nueva, potencia_nueva, resistencia_nueva, telefono_nuevo, check_disc, check_wa, str(fecha_ingreso), usuario_actual, ex_clan_nuevo, clan_actual_id, miembro_bd[0])
                                    )
                                else:
                                    cursor_write.execute(
                                        "INSERT INTO miembros (nombre, clase, resonancia, ic, armadura, penetracion_armadura, potencia, resistencia, telefono, usa_discord, usa_whatsapp, fecha_ingreso, estado, alta_realizada_por, ex_clan, clan_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Activo', ?, ?, ?)",
                                        (nombre_nuevo, clase_nueva_norm, reso_nueva, ic_nuevo, armadura_nueva, pen_armadura_nueva, potencia_nueva, resistencia_nueva, telefono_nuevo, check_disc, check_wa, str(fecha_ingreso), usuario_actual, ex_clan_nuevo, clan_actual_id)
                                    )
                                conexion_write.commit()
                                conexion_write.close()
                                st.cache_data.clear()
                                st.success(
                                    f"✅ ¡{nombre_nuevo} dado de alta con éxito!")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error al guardar: {e}")

    # ==========================================
    # PESTAÑA 2: BAJA INDIVIDUAL
    # ==========================================
    with tab_baja:
        st.subheader("Formulario de Salida del Clan")
        try:
            df_activos = obtener_roster_activos()
        except:
            df_activos = pd.DataFrame()

        if not df_activos.empty:
            with st.form("form_baja"):
                miembro_baja = st.selectbox(
                    "Seleccionar Miembro:", df_activos['nombre'], key="select_baja_ind")
                fechas_jsd_baja, idx_jsd_baja = obtener_opciones_fechas_jsd()
                fecha_baja = st.selectbox(
                    "Fecha de Baja:",
                    options=fechas_jsd_baja,
                    index=idx_jsd_baja,
                    format_func=formatear_fecha_jsd,
                    key="baja_fecha_baja_jsd"
                )
                motivo_baja = st.text_area("Motivo de la baja:").strip()
                es_veto = st.checkbox("🚨 Agregar a Vetados (Definitiva)")
                if st.form_submit_button("❌ Procesar Baja"):
                    if not motivo_baja:
                        st.error("⚠️ Obligatorio especificar motivo.")
                    else:
                        try:
                            conexion_write = conectar_bd()
                            cursor_write = conexion_write.cursor()
                            miembro_id = df_activos[df_activos['nombre']
                                                    == miembro_baja]['id'].values[0]
                            nuevo_estado = 'Expulsado' if es_veto else 'Inactivo'
                            usuario_actual = st.session_state.get(
                                'usuario', 'Desconocido')
                            cursor_write.execute("UPDATE miembros SET estado=?, fecha_baja=?, motivo_baja=?, baja_realizada_por=? WHERE id=?", (
                                nuevo_estado, str(fecha_baja), motivo_baja, usuario_actual, int(miembro_id)))
                            if es_veto:
                                cursor_write.execute("INSERT INTO sanciones (miembro_id, tipo_sancion_id, motivo, fecha) VALUES (?, 2, ?, ?)", (int(
                                    miembro_id), motivo_baja, str(fecha_baja)))
                            conexion_write.commit()
                            conexion_write.close()
                            st.cache_data.clear()
                            st.success(f"❌ {miembro_baja} dado de baja.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {e}")

    # ==========================================
    # PESTAÑA 3: BUSCAR Y MODIFICAR
    # ==========================================
    with tab_modificar:
        st.subheader("🔍 Buscar y Modificar Miembro")
        st.markdown(
            "Busca a un jugador para actualizar sus estadísticas. **Esta acción no altera sus fechas de ingreso o baja históricas.**")

        filtro_estado = st.radio("Filtro de búsqueda:", [
                                 "Activos", "Inactivos/Expulsados", "Todos"], horizontal=True)

        try:
            conexion = conectar_bd()
            clan_actual_id = int(st.session_state.get('clan_id', 1))
            if filtro_estado == "Activos":
                query = "SELECT * FROM miembros WHERE estado='Activo' AND clan_id = ? ORDER BY nombre"
                df_busqueda = pd.read_sql_query(query, conexion, params=(clan_actual_id,))
            elif filtro_estado == "Inactivos/Expulsados":
                query = "SELECT * FROM miembros WHERE estado IN ('Inactivo', 'Expulsado') AND clan_id = ? ORDER BY nombre"
                df_busqueda = pd.read_sql_query(query, conexion, params=(clan_actual_id,))
            else:
                query = "SELECT * FROM miembros WHERE clan_id = ? ORDER BY nombre"
                df_busqueda = pd.read_sql_query(query, conexion, params=(clan_actual_id,))
            conexion.close()
        except Exception:
            df_busqueda = pd.DataFrame()

        if not df_busqueda.empty:
            jugador_sel = st.selectbox(
                "Selecciona el jugador a modificar:", df_busqueda['nombre'])
            jugador_data = df_busqueda[df_busqueda['nombre']
                                       == jugador_sel].iloc[0]

            color_estado = "green" if jugador_data['estado'] == 'Activo' else "red"
            st.markdown(
                f"Modificando a: **{jugador_sel}** | Estado actual: <span style='color:{color_estado}; font-weight:bold'>{jugador_data['estado']}</span>", unsafe_allow_html=True)

            try:
                clases_permitidas = obtener_clases()['nombre'].tolist()
            except:
                clases_permitidas = ["Bárbaro", "Guerrero Divino", "Cazador de Demonios", "Monje", "Nigromante",
                                     "Arcanista", "Caballero Sangriento", "Tempestario", "Druida", "Brujo", "Desconocida"]

            # Parsear teléfono para preselección
            tel_db = jugador_data['telefono'] if pd.notna(jugador_data['telefono']) else ""
            idx_prefijo, num_local = parsear_telefono(tel_db)
            val_int = lambda col: int(round(float(jugador_data[col]))) if (col in jugador_data and pd.notna(jugador_data[col])) else 0

            with st.form("form_modificar"):
                nombre_mod = st.text_input(
                    "Nombre del Personaje (Nick):", value=str(jugador_data['nombre'])).strip()
                clase_actual = jugador_data['clase']
                idx_clase = clases_permitidas.index(
                    clase_actual) if clase_actual in clases_permitidas else 0

                clase_mod = st.selectbox(
                    "Clase:", clases_permitidas, index=idx_clase)

                col_a, col_b = st.columns(2)
                with col_a:
                    reso_mod = st.number_input(
                        "Resonancia:", min_value=0, step=50, value=val_int('resonancia'))
                    st.write("Teléfono de Contacto:")
                    col_prefijo, col_numero = st.columns([1.2, 3])
                    with col_prefijo:
                        prefijo_mod = st.selectbox(
                            "Prefijo",
                            OPCIONES_TELEFONO,
                            index=idx_prefijo,
                            label_visibility="collapsed",
                            key=f"mod_prefijo_{jugador_data['id']}"
                        )
                    with col_numero:
                        numero_mod = st.text_input(
                            "Número local",
                            value=num_local,
                            label_visibility="collapsed",
                            key=f"mod_numero_{jugador_data['id']}"
                        ).strip()
                    telefono_mod = f"{prefijo_mod} {numero_mod}".strip() if numero_mod else ""
                with col_b:
                    ic_mod = st.number_input(
                        "Índice de Combate (IC):", min_value=0, step=10, value=val_int('ic'))

                st.markdown("##### Atributos Secundarios (Opcionales)")
                col_ms1, col_ms2 = st.columns(2)
                with col_ms1:
                    armadura_mod = st.number_input(
                        "Armadura:", min_value=0, step=10, value=val_int('armadura'))
                    potencia_mod = st.number_input(
                        "Potencia:", min_value=0, step=10, value=val_int('potencia'))
                with col_ms2:
                    pen_armadura_mod = st.number_input(
                        "Penetración de Armadura:", min_value=0, step=10, value=val_int('penetracion_armadura'))
                    resistencia_mod = st.number_input(
                        "Resistencia:", min_value=0, step=10, value=val_int('resistencia'))

                check_wa_mod = st.checkbox(
                    "¿Está en WhatsApp?", value=bool(jugador_data['usa_whatsapp']))
                check_disc_mod = st.checkbox(
                    "¿Está en Discord?", value=bool(jugador_data['usa_discord']))

                if st.form_submit_button("💾 Guardar Cambios"):
                    if not nombre_mod:
                        st.error("⚠️ El Nombre del Personaje es obligatorio.")
                    else:
                        try:
                            conexion_write = conectar_bd()
                            cursor_write = conexion_write.cursor()

                            # Validar duplicado si cambia de nombre
                            duplicado = False
                            if nombre_mod.lower() != jugador_data['nombre'].lower():
                                cursor_write.execute(
                                    "SELECT id FROM miembros WHERE LOWER(nombre) = LOWER(?) AND id != ?", (nombre_mod, int(jugador_data['id'])))
                                if cursor_write.fetchone():
                                    duplicado = True

                            if duplicado:
                                st.error(
                                    "❌ El nombre ingresado ya pertenece a otro miembro del clan.")
                                conexion_write.close()
                            else:
                                clase_mod_norm = normalizar_clase(clase_mod)
                                cursor_write.execute('''
                                    UPDATE miembros 
                                    SET nombre=?, clase=?, resonancia=?, ic=?, armadura=?, penetracion_armadura=?, potencia=?, resistencia=?, telefono=?, usa_discord=?, usa_whatsapp=? 
                                    WHERE id=?
                                ''', (nombre_mod, clase_mod_norm, reso_mod, ic_mod, armadura_mod, pen_armadura_mod, potencia_mod, resistencia_mod, telefono_mod, check_disc_mod, check_wa_mod, int(jugador_data['id'])))
                                conexion_write.commit()
                                conexion_write.close()
                                st.cache_data.clear()
                                st.success(
                                    f"✅ ¡Datos de **{nombre_mod}** actualizados sin afectar su antigüedad!")
                                st.rerun()
                        except Exception as e:
                            st.error(f"Error al modificar: {e}")
        else:
            st.info("No se encontraron jugadores bajo el filtro seleccionado.")

    # ==========================================
    # PESTAÑA 4: ROTACIÓN / TRASPASO DE CLAN
    # ==========================================
    with tab_rotacion:
        st.subheader("🔄 Rotación y Transferencia de Miembros entre Clanes")
        st.markdown(
            "Transfiere uno o varios jugadores activos de un clan a otro en un solo paso. "
            "**Los jugadores conservan todo su historial:** estadísticas de guerra, asistencias, resonancia, IC y teléfono."
        )

        try:
            df_todos_clanes = obtener_clanes()
            if len(df_todos_clanes) < 2:
                st.warning("Se necesitan al menos 2 clanes activos para realizar transferencias.")
            else:
                clanes_dict = {int(r['id']): str(r['nombre']) for _, r in df_todos_clanes.iterrows()}
                clan_sesion_id = int(st.session_state.get('clan_id', 1))
                ids_clanes = list(clanes_dict.keys())

                col_orig, col_dest = st.columns(2)
                with col_orig:
                    idx_orig = ids_clanes.index(clan_sesion_id) if clan_sesion_id in ids_clanes else 0
                    clan_origen_sel = st.selectbox(
                        "📤 Clan de Origen (desde donde salen):",
                        options=ids_clanes,
                        format_func=lambda cid: f"🛡️ {clanes_dict[cid]}",
                        index=idx_orig,
                        key="rot_clan_origen"
                    )

                opciones_destino = [cid for cid in ids_clanes if cid != clan_origen_sel]
                with col_dest:
                    clan_destino_sel = st.selectbox(
                        "📥 Clan de Destino (hacia donde van):",
                        options=opciones_destino,
                        format_func=lambda cid: f"⚔️ {clanes_dict[cid]}",
                        key="rot_clan_destino"
                    )

                df_activos_origen = obtener_roster_activos(clan_origen_sel)

                if df_activos_origen.empty:
                    st.info(f"No hay miembros activos en **{clanes_dict[clan_origen_sel]}** para transferir.")
                else:
                    jugadores_seleccionados = st.multiselect(
                        f"Selecciona uno o varios jugadores de {clanes_dict[clan_origen_sel]} ({len(df_activos_origen)} activos):",
                        options=df_activos_origen['nombre'].tolist(),
                        placeholder="Elige uno o más jugadores...",
                        key="rot_multiselect_jugadores"
                    )

                    motivo_rotacion = st.text_input(
                        "Motivo de la transferencia (Opcional):",
                        placeholder="Ej: Rotación a UИИATUЯAL / Refuerzo de Guerra",
                        key="rot_motivo"
                    ).strip()

                    if jugadores_seleccionados:
                        st.info(
                            f"⚡ Se transferirán **{len(jugadores_seleccionados)}** jugador(es) desde "
                            f"**{clanes_dict[clan_origen_sel]}** hacia **{clanes_dict[clan_destino_sel]}**: "
                            f"{', '.join(jugadores_seleccionados)}"
                        )

                        if st.button(
                            f"🚀 Confirmar Transferencia de {len(jugadores_seleccionados)} Jugador(es) a {clanes_dict[clan_destino_sel]}",
                            type="primary",
                            key="btn_confirmar_rotacion"
                        ):
                            try:
                                conn_rot = conectar_bd()
                                cur_rot = conn_rot.cursor()
                                ids_mover = df_activos_origen[
                                    df_activos_origen['nombre'].isin(jugadores_seleccionados)
                                ]['id'].astype(int).tolist()

                                for mid in ids_mover:
                                    cur_rot.execute(
                                        "UPDATE miembros SET clan_id = ?, estado = 'Activo' WHERE id = ?",
                                        (int(clan_destino_sel), int(mid))
                                    )
                                conn_rot.commit()
                                conn_rot.close()
                                st.cache_data.clear()
                                st.success(
                                    f"🎉 ¡Transferencia exitosa! {len(ids_mover)} jugador(es) ahora pertenecen a **{clanes_dict[clan_destino_sel]}**."
                                )
                                st.rerun()
                            except Exception as ex_rot:
                                st.error(f"Error al transferir jugadores: {ex_rot}")
        except Exception as e_rot:
            st.error(f"Error al cargar el módulo de rotación: {e_rot}")

    # ==========================================
    # PESTAÑAS ADMINISTRADOR
    # ==========================================
    if es_admin:
        with tab_alta_masiva:
            clan_actual_id_vista = int(st.session_state.get('clan_id', 1))
            nombre_clan_vista = st.session_state.get('clan_nombre', 'Clan Actual')
            st.subheader(f"📥 Carga y Actualización Masiva — {nombre_clan_vista}")
            st.markdown(
                f"Sube un archivo `.csv` o `.xlsx` estructurado para registrar o actualizar los miembros activos de **{nombre_clan_vista}**.")

            # --- Generador Dinámico de Plantilla Excel ---
            import io
            import unicodedata
            df_plantilla = pd.DataFrame(
                columns=['Nombre', 'Clase', 'Resonancia', 'IC', 'Armadura', 'Penetración de Armadura', 'Potencia', 'Resistencia', 'Telefono', 'WhatsApp', 'Discord'])
            # Fila de ejemplo
            df_plantilla.loc[0] = ['EjemploNombre', 'Nigromante',
                                   1000, 15000, 2500, 2800, 2100, 2200, '+123456789', 'Si', 'Si']

            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                df_plantilla.to_excel(
                    writer, index=False, sheet_name='Plantilla Roster')
            buffer.seek(0)

            st.download_button(
                label="📥 Descargar Plantilla Excel (.xlsx)",
                data=buffer,
                file_name="plantilla_miembros_dunedain.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                help="Descarga una plantilla de ejemplo estructurada para rellenar tus datos masivamente"
            )

            st.info("💡 **Regla de actualización masiva:**\n"
                    "- Si el jugador **ya existe y está activo**, se actualizarán su Clase, Resonancia, IC, Armadura, Penetración de Armadura, Potencia, Resistencia, Teléfono, WhatsApp y Discord con los nuevos datos.\n"
                    "- Si el jugador **ya existía pero estaba inactivo/expulsado**, se reactivará (estado 'Activo') y se actualizarán sus estadísticas (excepto si tiene veto definitivo).\n"
                    "- Si el jugador es **nuevo**, se creará desde cero en estado 'Activo' con toda su información provista.")

            archivo_masivo = st.file_uploader(
                "Subir archivo de roster (.csv o .xlsx):", type=['csv', 'xlsx'])

            if archivo_masivo:
                if st.button("🚀 Procesar Carga Masiva", type="primary"):
                    try:
                        df_masivo = pd.read_csv(archivo_masivo) if archivo_masivo.name.endswith(
                            '.csv') else pd.read_excel(archivo_masivo)
                        df_masivo.columns = [str(c).strip()
                                             for c in df_masivo.columns]

                        def normalizar_col_key(texto):
                            s = unicodedata.normalize('NFKD', str(texto).strip().lower())
                            return "".join(ch for ch in s if not unicodedata.combining(ch))

                        mapa_cols = {normalizar_col_key(c): c for c in df_masivo.columns}

                        def obtener_valor_col(fila_obj, *aliases):
                            for alias in aliases:
                                key = normalizar_col_key(alias)
                                if key in mapa_cols:
                                    return fila_obj.get(mapa_cols[key])
                            return None

                        if normalizar_col_key('Nombre') not in mapa_cols:
                            st.error(
                                "❌ El archivo debe contener obligatoriamente una columna llamada 'Nombre'.")
                        else:
                            col_nombre_masivo = mapa_cols[normalizar_col_key('Nombre')]
                            conexion = conectar_bd()
                            cursor = conexion.cursor()
                            hoy = str(date.today())
                            usuario_actual = st.session_state.get(
                                'usuario', 'Desconocido')

                            # Cargar clases una sola vez para optimizar la carga masiva
                            try:
                                lista_clases_masiva = obtener_clases()['nombre'].tolist()
                            except:
                                lista_clases_masiva = None

                            clan_actual_id = int(st.session_state.get('clan_id', 1))

                            # Precargar todos los miembros existentes (matching Unicode case-insensitive en Python)
                            cursor.execute(
                                "SELECT id, nombre, estado, resonancia, ic, telefono, clan_id, armadura, penetracion_armadura, potencia, resistencia FROM miembros"
                            )
                            mapa_miembros_bd = {}
                            for row_m in cursor.fetchall():
                                if row_m[1]:
                                    mapa_miembros_bd[str(row_m[1]).strip().lower()] = row_m

                            # Precargar vetos definitivos
                            cursor.execute(
                                "SELECT DISTINCT s.miembro_id FROM sanciones s JOIN tipos_sancion t ON s.tipo_sancion_id = t.id WHERE t.nombre='Definitiva'"
                            )
                            ids_vetados = {int(r[0]) for r in cursor.fetchall() if r[0] is not None}

                            # Listas para reporte visual
                            lista_nuevos = []
                            lista_actualizados = []
                            lista_reingresos = []
                            lista_transferidos = []
                            lista_bloqueados = []

                            for _, fila in df_masivo.iterrows():
                                nom = str(fila[col_nombre_masivo]).strip()
                                if not nom or nom.lower() == 'nan':
                                    continue

                                # Funciones auxiliares robustas de parseo
                                def limpiar_string(val, default=""):
                                    if val is None or pd.isna(val) or str(val).strip().lower() == 'nan':
                                        return default
                                    return str(val).strip()

                                def limpiar_int(val, default=0):
                                    try:
                                        if val is None or pd.isna(val):
                                            return default
                                        return int(float(val))
                                    except:
                                        return default

                                cla = normalizar_clase(limpiar_string(
                                    obtener_valor_col(fila, 'Clase'), 'Desconocida'), clases_db=lista_clases_masiva)
                                res = limpiar_int(obtener_valor_col(fila, 'Resonancia'), 0)
                                ic = limpiar_int(obtener_valor_col(fila, 'IC'), 0)
                                arm = limpiar_int(obtener_valor_col(fila, 'Armadura'), 0)
                                pen_arm = limpiar_int(obtener_valor_col(fila, 'Penetración de Armadura', 'Penetracion de Armadura'), 0)
                                pot = limpiar_int(obtener_valor_col(fila, 'Potencia'), 0)
                                resis = limpiar_int(obtener_valor_col(fila, 'Resistencia'), 0)
                                tel = limpiar_string(obtener_valor_col(fila, 'Telefono', 'Teléfono'), '')
                                if tel.endswith('.0'):
                                    tel = tel[:-2]

                                wa_str = limpiar_string(
                                    obtener_valor_col(fila, 'WhatsApp'), 'No').lower()
                                disc_str = limpiar_string(
                                    obtener_valor_col(fila, 'Discord'), 'No').lower()

                                wa = 1 if wa_str in [
                                    'si', 'sí', 'yes', 'true', '1'] else 0
                                disc = 1 if disc_str in [
                                    'si', 'sí', 'yes', 'true', '1'] else 0

                                bd_data = mapa_miembros_bd.get(nom.lower())

                                if bd_data:
                                    id_jugador = int(bd_data[0])
                                    estado_actual = bd_data[2]
                                    reso_bd = bd_data[3]
                                    ic_bd = bd_data[4]
                                    tel_bd = bd_data[5]
                                    clan_anterior = int(bd_data[6]) if (len(bd_data) > 6 and bd_data[6] is not None) else 1
                                    arm_bd = bd_data[7] if len(bd_data) > 7 and bd_data[7] is not None else 0
                                    pen_arm_bd = bd_data[8] if len(bd_data) > 8 and bd_data[8] is not None else 0
                                    pot_bd = bd_data[9] if len(bd_data) > 9 and bd_data[9] is not None else 0
                                    resis_bd = bd_data[10] if len(bd_data) > 10 and bd_data[10] is not None else 0

                                    if id_jugador in ids_vetados:
                                        lista_bloqueados.append(nom)
                                    else:
                                        reso_bd_val = reso_bd if (reso_bd is not None) else 0
                                        ic_bd_val = ic_bd if (ic_bd is not None) else 0
                                        tel_bd_val = str(tel_bd).strip() if (tel_bd is not None) else ""

                                        reso_final = res if res > 0 else reso_bd_val
                                        ic_final = ic if ic > 0 else ic_bd_val
                                        arm_final = arm if arm > 0 else int(arm_bd)
                                        pen_arm_final = pen_arm if pen_arm > 0 else int(pen_arm_bd)
                                        pot_final = pot if pot > 0 else int(pot_bd)
                                        resis_final = resis if resis > 0 else int(resis_bd)
                                        tel_final = tel if tel != "" else tel_bd_val

                                        if clan_anterior != clan_actual_id:
                                            # Viene de otro clan (activo o inactivo): transferir y activar en el clan actual
                                            cursor.execute('''
                                                UPDATE miembros 
                                                SET estado='Activo', fecha_ingreso=?, fecha_baja=NULL, motivo_baja=NULL, baja_realizada_por=NULL,
                                                    clase=?, resonancia=?, ic=?, armadura=?, penetracion_armadura=?, potencia=?, resistencia=?, telefono=?, usa_discord=?, usa_whatsapp=?, alta_realizada_por=?, clan_id=? 
                                                WHERE id=?
                                            ''', (hoy, cla, reso_final, ic_final, arm_final, pen_arm_final, pot_final, resis_final, tel_final, disc, wa, usuario_actual, clan_actual_id, id_jugador))
                                            lista_transferidos.append(nom)
                                        elif estado_actual != 'Activo':
                                            # Estaba inactivo en este mismo clan: reactivar
                                            cursor.execute('''
                                                UPDATE miembros 
                                                SET estado='Activo', fecha_ingreso=?, fecha_baja=NULL, motivo_baja=NULL, baja_realizada_por=NULL,
                                                    clase=?, resonancia=?, ic=?, armadura=?, penetracion_armadura=?, potencia=?, resistencia=?, telefono=?, usa_discord=?, usa_whatsapp=?, alta_realizada_por=?, clan_id=? 
                                                WHERE id=?
                                            ''', (hoy, cla, reso_final, ic_final, arm_final, pen_arm_final, pot_final, resis_final, tel_final, disc, wa, usuario_actual, clan_actual_id, id_jugador))
                                            lista_reingresos.append(nom)
                                        else:
                                            # Ya estaba activo en este clan: actualizar estadísticas
                                            cursor.execute('''
                                                UPDATE miembros 
                                                SET clase=?, resonancia=?, ic=?, armadura=?, penetracion_armadura=?, potencia=?, resistencia=?, telefono=?, usa_discord=?, usa_whatsapp=?, clan_id=? 
                                                WHERE id=?
                                            ''', (cla, reso_final, ic_final, arm_final, pen_arm_final, pot_final, resis_final, tel_final, disc, wa, clan_actual_id, id_jugador))
                                            lista_actualizados.append(nom)
                                else:
                                    # Insertar miembro completamente nuevo en este clan
                                    cursor.execute('''
                                        INSERT INTO miembros 
                                        (nombre, clase, resonancia, ic, armadura, penetracion_armadura, potencia, resistencia, telefono, usa_discord, usa_whatsapp, fecha_ingreso, estado, alta_realizada_por, clan_id) 
                                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Activo', ?, ?)
                                    ''', (nom, cla, res, ic, arm, pen_arm, pot, resis, tel, disc, wa, hoy, usuario_actual, clan_actual_id))
                                    lista_nuevos.append(nom)

                            conexion.commit()
                            conexion.close()
                            st.cache_data.clear()

                            st.success(
                                f"🎉 ¡Procesamiento masivo finalizado exitosamente!")

                            if lista_nuevos:
                                st.warning(
                                    f"🆕 **{len(lista_nuevos)} Nuevos Miembros Registrados:**")
                                st.markdown(", ".join(lista_nuevos))

                            if lista_actualizados:
                                st.info(
                                    f"🔄 **{len(lista_actualizados)} Miembros Activos Actualizados:**")
                                st.markdown(", ".join(lista_actualizados))

                            if lista_transferidos:
                                st.success(
                                    f"🔀 **{len(lista_transferidos)} Miembros Transferidos y Activados en {nombre_clan_vista}:**")
                                st.markdown(", ".join(lista_transferidos))

                            if lista_reingresos:
                                st.success(
                                    f"✨ **{len(lista_reingresos)} Reingresos Exitosos (Ex-miembros reactivados):**")
                                st.markdown(", ".join(lista_reingresos))

                            if lista_bloqueados:
                                st.error(
                                    f"🚫 **Se ignoraron por poseer Veto Definitivo:** {', '.join(lista_bloqueados)}")

                            if not lista_nuevos and not lista_actualizados and not lista_reingresos and not lista_bloqueados:
                                st.info(
                                    "Todos los jugadores del archivo ya se encontraban activos e idénticos en el sistema.")

                    except Exception as e:
                        st.error(f"Error al procesar el archivo: {e}")

        with tab_baja_masiva:
            st.subheader("💥 Limpieza General de Miembros")
            st.error(
                "⚠️ **ESTA ACCIÓN ES IRREVERSIBLE:** Dará de baja a TODOS los miembros activos del clan, cambiándolos a estado 'Inactivo'.")

            motivo_masivo = st.text_area(
                "Motivo de la baja masiva (Ej: Fin de ciclo, limpieza de temporada, etc.):").strip()
            st.markdown("¿Desea continuar con la baja masiva?")

            col_si, col_no = st.columns(2)

            with col_si:
                if st.button("✔️ Sí, dar de baja a todos", type="primary", use_container_width=True):
                    if not motivo_masivo:
                        st.error(
                            "❌ El motivo de la baja masiva es obligatorio.")
                    else:
                        try:
                            conexion = conectar_bd()
                            cursor = conexion.cursor()
                            hoy = str(date.today())
                            usuario_actual = st.session_state.get(
                                'usuario', 'Desconocido')

                            clan_actual_id = int(st.session_state.get('clan_id', 1))
                            cursor.execute(
                                "UPDATE miembros SET estado='Inactivo', fecha_baja=?, motivo_baja=?, baja_realizada_por=? WHERE estado='Activo' AND clan_id = ?",
                                (hoy, motivo_masivo, usuario_actual, clan_actual_id)
                            )
                            afectados = cursor.rowcount
                            conexion.commit()
                            conexion.close()
                            st.cache_data.clear()

                            st.success(
                                f"✅ Baja masiva ejecutada. {afectados} miembros pasaron a estado Inactivo.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error crítico en base de datos: {e}")

            with col_no:
                if st.button("❌ No, cancelar acción", use_container_width=True):
                    st.info(
                        "Acción abortada por seguridad. No se alteró ningún registro.")

        with tab_cambio_clase_masiva:
            st.subheader("🔄 Cambio de Clase y Rango Masivo")
            st.markdown(
                "Sube el archivo CSV de exportación del juego para actualizar en bloque la **Clase** y el **Rango de Sombra** "
                "de todos los personajes activos."
            )

            archivo_clase_masiva = st.file_uploader(
                "Subir archivo de exportación (.csv o .xlsx):",
                type=['csv', 'xlsx'],
                key="uploader_cambio_clase"
            )

            if archivo_clase_masiva:
                try:
                    # Detectar y leer formato
                    if archivo_clase_masiva.name.endswith('.csv'):
                        df_subido = pd.read_csv(archivo_clase_masiva)
                    else:
                        df_subido = pd.read_excel(archivo_clase_masiva)

                    # Normalizar nombres de columnas a minúsculas y sin espacios
                    columnas_archivo = {c.strip().lower(): c.strip()
                                        for c in df_subido.columns}

                    col_nombre = None
                    for pos in ['nombre', 'nombre de personaje', 'jugador', 'name']:
                        if pos in columnas_archivo:
                            col_nombre = columnas_archivo[pos]
                            break

                    col_clase = None
                    for pos in ['clase', 'class']:
                        if pos in columnas_archivo:
                            col_clase = columnas_archivo[pos]
                            break

                    col_rango = None
                    for pos in ['rango de sombra', 'rango sombra', 'rango', 'shadow rank']:
                        if pos in columnas_archivo:
                            col_rango = columnas_archivo[pos]
                            break

                    # Validar estructura mínima
                    if not col_nombre or not col_clase:
                        st.error(
                            "❌ El archivo debe contener al menos las columnas de 'Nombre' (o Jugador) y 'Clase'.")
                    else:
                        # Extraer lista de nombres limpia de espacios accidentales (normalización requerida)
                        nombres_csv = df_subido[col_nombre].dropna().astype(
                            str).str.strip().unique().tolist()

                        # Consultar miembros activos
                        df_activos = obtener_roster_activos()

                        nombres_activos_set = {n.strip().lower()
                                               for n in df_activos['nombre']}

                        # Buscar jugadores del CSV que no estén registrados en activos (normalizado)
                        no_registrados = [n for n in nombres_csv if n.strip(
                        ).lower() not in nombres_activos_set]

                        if no_registrados:
                            st.error(
                                f"❌ **Error de Validación:** Los siguientes **{len(no_registrados)}** jugadores del archivo "
                                f"no se encuentran registrados como miembros **activos** en el sistema:\n\n"
                                f"{', '.join(no_registrados)}"
                            )
                            st.info(
                                "💡 Registra primero a estos miembros individual o masivamente en la pestaña respectiva "
                                "antes de realizar la actualización de clases."
                            )
                            # Botón de guardar deshabilitado
                            st.button("Confirmar Cambios de Clase",
                                      disabled=True, key="btn_cambio_clase_disabled")
                        else:
                            st.success(
                                "✅ Todos los personajes del archivo coinciden con miembros activos en el sistema.")

                            if st.button("Confirmar Cambios de Clase", type="primary", key="btn_cambio_clase_enabled"):
                                try:
                                    conexion_write = conectar_bd()
                                    cursor_write = conexion_write.cursor()

                                    # Consultar nombres de clases en base de datos para alias
                                    try:
                                        clases_db = obtener_clases()['nombre'].tolist()
                                    except:
                                        clases_db = None

                                    actualizados = 0
                                    for _, fila in df_subido.iterrows():
                                        nom = str(fila[col_nombre]).strip()
                                        cla_sucia = str(
                                            fila[col_clase]).strip()

                                        # Rango de Sombra opcional
                                        rango = "Sin Rango"
                                        if col_rango and pd.notna(fila[col_rango]):
                                            rango = str(
                                                fila[col_rango]).strip()

                                        # Normalizar y mapear usando los alias definidos en la base de datos
                                        cla_norm = normalizar_clase(
                                            cla_sucia, clases_db=clases_db)

                                        # Actualizar únicamente clase y rango_sombra
                                        clan_actual_id = int(st.session_state.get('clan_id', 1))
                                        cursor_write.execute(
                                            "UPDATE miembros SET clase = ?, rango_sombra = ? WHERE LOWER(nombre) = LOWER(?) AND estado = 'Activo' AND clan_id = ?",
                                            (cla_norm, rango, nom, clan_actual_id)
                                        )
                                        actualizados += cursor_write.rowcount

                                    conexion_write.commit()
                                    conexion_write.close()
                                    st.cache_data.clear()
                                    st.success(
                                        f"🎉 ¡Actualización masiva completada! Se actualizaron {actualizados} miembros activos.")
                                    st.rerun()
                                except Exception as e:
                                    st.error(
                                        f"❌ Error al procesar la actualización en base de datos: {e}")
                except Exception as e:
                    st.error(f"❌ Error al leer el archivo: {e}")
