import streamlit as st
import pandas as pd
from database import conectar_bd, obtener_roles


def limpiar_nombre_rol(nombre):
    return " ".join(str(nombre).strip().split())


def mostrar():
    st.title("🎭 Administración de Roles")
    st.markdown(
        "Crea, modifica y elimina los roles globales del sistema. Los roles registrados aquí aparecen en la columna **Rol** de la *Planilla de Control de Asistencia y Distribución de Salas* para todos los clanes."
    )

    try:
        df_roles = obtener_roles()
    except Exception as e:
        st.error(f"Error al cargar los roles: {e}")
        df_roles = pd.DataFrame(columns=["id", "nombre"])

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("📋 Roles Registrados")
        if not df_roles.empty:
            df_roles_visual = df_roles.copy()
            df_roles_visual.insert(0, "#", range(1, len(df_roles_visual) + 1))
            st.dataframe(
                df_roles_visual,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "id": None,
                    "#": st.column_config.NumberColumn("#", width="small"),
                    "nombre": "Nombre del Rol"
                }
            )
        else:
            st.info("No hay roles registrados. Agrega tu primer rol desde el formulario.")

    with col2:
        st.subheader("🆕 Agregar Nuevo Rol")
        with st.form("form_nuevo_rol"):
            nuevo_rol = st.text_input("Nombre del rol a crear:", placeholder="Ej: DPS, Tank, Support...")
            submit_crear = st.form_submit_button("💾 Guardar Rol")

            if submit_crear:
                rol_limpio = limpiar_nombre_rol(nuevo_rol)
                if not rol_limpio:
                    st.error("⚠️ El nombre del rol no puede estar vacío.")
                elif rol_limpio.lower() == "seleccione":
                    st.error("⚠️ 'Seleccione' es un valor reservado y no puede usarse como nombre de rol.")
                else:
                    try:
                        conn_w = conectar_bd()
                        cursor_w = conn_w.cursor()
                        cursor_w.execute(
                            "SELECT id FROM roles WHERE LOWER(nombre) = LOWER(?)",
                            (rol_limpio,)
                        )
                        if cursor_w.fetchone():
                            st.error(f"⚠️ El rol '{rol_limpio}' ya está registrado.")
                            conn_w.close()
                        else:
                            cursor_w.execute(
                                "INSERT INTO roles (nombre) VALUES (?)",
                                (rol_limpio,)
                            )
                            conn_w.commit()
                            conn_w.close()
                            st.cache_data.clear()
                            st.success(f"✅ ¡Rol '{rol_limpio}' creado con éxito!")
                            st.rerun()
                    except Exception as e:
                        st.error(f"Error al guardar el rol: {e}")

        st.write("")
        st.divider()
        st.write("")

        st.subheader("✏️ Modificar Rol Existente")
        if not df_roles.empty:
            opciones_roles = df_roles["nombre"].tolist()
            with st.form("form_modificar_rol"):
                rol_a_editar = st.selectbox("Seleccione el rol a modificar:", opciones_roles)
                nuevo_nombre_rol = st.text_input("Nuevo nombre para el rol:")
                submit_modificar = st.form_submit_button("🔄 Actualizar Rol")

                if submit_modificar:
                    rol_limpio_mod = limpiar_nombre_rol(nuevo_nombre_rol)
                    if not rol_limpio_mod:
                        st.error("⚠️ El nuevo nombre no puede estar vacío.")
                    elif rol_limpio_mod.lower() == "seleccione":
                        st.error("⚠️ 'Seleccione' es un valor reservado y no puede usarse como nombre de rol.")
                    else:
                        row_editar = df_roles[df_roles["nombre"] == rol_a_editar].iloc[0]
                        rol_id = int(row_editar["id"])

                        try:
                            conn_w = conectar_bd()
                            cursor_w = conn_w.cursor()
                            cursor_w.execute(
                                "SELECT id FROM roles WHERE LOWER(nombre) = LOWER(?) AND id <> ?",
                                (rol_limpio_mod, rol_id)
                            )
                            if cursor_w.fetchone():
                                st.error(f"⚠️ El rol '{rol_limpio_mod}' ya está registrado con otro ID.")
                                conn_w.close()
                            else:
                                cursor_w.execute(
                                    "UPDATE roles SET nombre = ? WHERE id = ?",
                                    (rol_limpio_mod, rol_id)
                                )
                                cursor_w.execute(
                                    "UPDATE asistencia SET habilidad = ? WHERE habilidad = ?",
                                    (rol_limpio_mod, rol_a_editar)
                                )
                                conn_w.commit()
                                conn_w.close()
                                st.cache_data.clear()
                                st.success(f"✅ ¡Rol actualizado a '{rol_limpio_mod}' exitosamente!")
                                st.rerun()
                        except Exception as e:
                            st.error(f"Error al actualizar el rol: {e}")

            st.write("")
            st.divider()
            st.write("")

            st.subheader("🗑️ Eliminar Rol")
            with st.form("form_eliminar_rol"):
                rol_a_eliminar = st.selectbox("Seleccione el rol a eliminar:", opciones_roles)
                confirmar_eliminacion = st.checkbox("Confirmo que deseo eliminar este rol")
                submit_eliminar = st.form_submit_button("🗑️ Eliminar Rol")

                if submit_eliminar:
                    if not confirmar_eliminacion:
                        st.warning("⚠️ Debes marcar la casilla de confirmación antes de eliminar el rol.")
                    else:
                        row_eliminar = df_roles[df_roles["nombre"] == rol_a_eliminar].iloc[0]
                        rol_id = int(row_eliminar["id"])
                        try:
                            conn_w = conectar_bd()
                            cursor_w = conn_w.cursor()
                            cursor_w.execute("DELETE FROM roles WHERE id = ?", (rol_id,))
                            conn_w.commit()
                            conn_w.close()
                            st.cache_data.clear()
                            st.success(f"✅ ¡Rol '{rol_a_eliminar}' eliminado con éxito!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error al eliminar el rol: {e}")
        else:
            st.info("No hay roles disponibles para modificar.")
