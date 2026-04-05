"""
Utilidades para generar documentos PDF.
Facturas, reportes de inventario y reportes contables.
"""
import io
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch, cm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

logger = logging.getLogger(__name__)

# Paleta de colores corporativa
COLOR_PRIMARIO = colors.HexColor("#2563EB")   # Azul
COLOR_SECUNDARIO = colors.HexColor("#1E40AF")  # Azul oscuro
COLOR_ACENTO = colors.HexColor("#10B981")      # Verde
COLOR_GRIS = colors.HexColor("#6B7280")
COLOR_FONDO = colors.HexColor("#F9FAFB")


def generar_factura_pdf(
    numero_factura: str,
    nombre_negocio: str,
    cliente_nombre: str,
    cliente_email: Optional[str],
    concepto: str,
    monto: float,
    fecha: datetime,
    metodo_pago: str,
    pago_id: int,
) -> bytes:
    """
    Genera una factura en PDF y retorna los bytes del archivo.

    Args:
        numero_factura: Número único de factura (ej: "FAC-2024-001")
        nombre_negocio: Nombre del negocio emisor
        cliente_nombre: Nombre del cliente
        cliente_email: Email del cliente
        concepto: Descripción del servicio/producto
        monto: Monto total pagado
        fecha: Fecha del pago
        metodo_pago: Método de pago utilizado
        pago_id: ID del pago en la base de datos

    Returns:
        bytes del PDF generado
    """
    try:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            rightMargin=2*cm,
            leftMargin=2*cm,
            topMargin=2*cm,
            bottomMargin=2*cm,
        )

        estilos = getSampleStyleSheet()
        elementos = []

        # Estilo título
        estilo_titulo = ParagraphStyle(
            "titulo",
            parent=estilos["Title"],
            fontSize=24,
            textColor=COLOR_PRIMARIO,
            spaceAfter=6,
            alignment=TA_CENTER,
        )

        # Estilo encabezado
        estilo_encabezado = ParagraphStyle(
            "encabezado",
            parent=estilos["Heading2"],
            fontSize=14,
            textColor=COLOR_SECUNDARIO,
            spaceAfter=4,
        )

        # Estilo normal
        estilo_normal = ParagraphStyle(
            "normal_custom",
            parent=estilos["Normal"],
            fontSize=10,
            textColor=colors.black,
            spaceAfter=4,
        )

        # Estilo derecha
        estilo_derecha = ParagraphStyle(
            "derecha",
            parent=estilos["Normal"],
            fontSize=10,
            alignment=TA_RIGHT,
        )

        # ---- ENCABEZADO ----
        elementos.append(Paragraph(nombre_negocio, estilo_titulo))
        elementos.append(HRFlowable(width="100%", thickness=2, color=COLOR_PRIMARIO))
        elementos.append(Spacer(1, 0.3*cm))

        # Número de factura y fecha
        datos_cabecera = [
            ["FACTURA", numero_factura],
            ["Fecha:", fecha.strftime("%d/%m/%Y %H:%M")],
            ["ID de Pago:", f"#{pago_id}"],
        ]
        tabla_cabecera = Table(datos_cabecera, colWidths=[4*cm, 8*cm])
        tabla_cabecera.setStyle(TableStyle([
            ("TEXTCOLOR", (0, 0), (0, -1), COLOR_GRIS),
            ("TEXTCOLOR", (1, 0), (1, 0), COLOR_PRIMARIO),
            ("FONTSIZE", (1, 0), (1, 0), 16),
            ("FONTNAME", (1, 0), (1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 1), (-1, -1), 10),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ]))
        elementos.append(tabla_cabecera)
        elementos.append(Spacer(1, 0.5*cm))

        # ---- DATOS DEL CLIENTE ----
        elementos.append(Paragraph("DATOS DEL CLIENTE", estilo_encabezado))
        elementos.append(HRFlowable(width="100%", thickness=1, color=COLOR_GRIS))
        elementos.append(Spacer(1, 0.2*cm))

        datos_cliente = [
            ["Nombre:", cliente_nombre],
            ["Email:", cliente_email or "No proporcionado"],
            ["Método de Pago:", metodo_pago.capitalize()],
        ]
        tabla_cliente = Table(datos_cliente, colWidths=[3.5*cm, 10*cm])
        tabla_cliente.setStyle(TableStyle([
            ("TEXTCOLOR", (0, 0), (0, -1), COLOR_GRIS),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
        ]))
        elementos.append(tabla_cliente)
        elementos.append(Spacer(1, 0.5*cm))

        # ---- DETALLE DEL SERVICIO ----
        elementos.append(Paragraph("DETALLE DEL SERVICIO", estilo_encabezado))
        elementos.append(HRFlowable(width="100%", thickness=1, color=COLOR_GRIS))
        elementos.append(Spacer(1, 0.2*cm))

        # Tabla de servicios
        datos_servicio = [
            ["Descripción", "Cantidad", "Precio Unit.", "Total"],
            [concepto, "1", f"${monto:,.2f}", f"${monto:,.2f}"],
        ]
        tabla_servicio = Table(
            datos_servicio,
            colWidths=[8*cm, 2*cm, 3.5*cm, 3.5*cm],
        )
        tabla_servicio.setStyle(TableStyle([
            # Encabezado de tabla
            ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARIO),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 11),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            # Filas de datos
            ("FONTSIZE", (0, 1), (-1, -1), 10),
            ("BACKGROUND", (0, 1), (-1, -1), COLOR_FONDO),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_GRIS),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, COLOR_FONDO]),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        elementos.append(tabla_servicio)
        elementos.append(Spacer(1, 0.3*cm))

        # ---- TOTAL ----
        datos_total = [
            ["", "Subtotal:", f"${monto:,.2f}"],
            ["", "IVA (16%):", f"${monto * 0.16:,.2f}"],
            ["", "TOTAL:", f"${monto * 1.16:,.2f}"],
        ]
        tabla_total = Table(datos_total, colWidths=[9*cm, 3.5*cm, 3.5*cm])
        tabla_total.setStyle(TableStyle([
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("FONTNAME", (1, 2), (-1, 2), "Helvetica-Bold"),
            ("FONTSIZE", (1, 2), (-1, 2), 12),
            ("TEXTCOLOR", (1, 2), (-1, 2), COLOR_PRIMARIO),
            ("BACKGROUND", (1, 2), (-1, 2), COLOR_FONDO),
            ("LINEABOVE", (1, 2), (-1, 2), 1, COLOR_PRIMARIO),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        elementos.append(tabla_total)
        elementos.append(Spacer(1, 1*cm))

        # ---- PIE DE PÁGINA ----
        elementos.append(HRFlowable(width="100%", thickness=1, color=COLOR_GRIS))
        elementos.append(Spacer(1, 0.2*cm))
        pie_texto = f"Gracias por su preferencia | {nombre_negocio} | Generado el {datetime.utcnow().strftime('%d/%m/%Y')}"
        elementos.append(Paragraph(pie_texto, ParagraphStyle(
            "pie", parent=estilos["Normal"], fontSize=8, textColor=COLOR_GRIS, alignment=TA_CENTER
        )))

        # Construir PDF
        doc.build(elementos)
        buffer.seek(0)
        return buffer.read()

    except Exception as e:
        logger.error(f"Error al generar factura PDF: {e}")
        raise


def generar_reporte_inventario_pdf(
    nombre_negocio: str,
    productos: List[Dict[str, Any]],
    estadisticas: Dict[str, Any],
    fecha: Optional[datetime] = None,
) -> bytes:
    """
    Genera el reporte semanal de inventario en PDF.

    Args:
        nombre_negocio: Nombre del negocio
        productos: Lista de productos con sus datos
        estadisticas: Estadísticas del inventario
        fecha: Fecha del reporte

    Returns:
        bytes del PDF generado
    """
    try:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm,
                                topMargin=2*cm, bottomMargin=2*cm)
        estilos = getSampleStyleSheet()
        elementos = []

        fecha_str = (fecha or datetime.utcnow()).strftime("%d/%m/%Y")

        # Título
        elementos.append(Paragraph(
            f"Reporte de Inventario - {nombre_negocio}",
            ParagraphStyle("tit", parent=estilos["Title"], fontSize=20,
                           textColor=COLOR_PRIMARIO, alignment=TA_CENTER)
        ))
        elementos.append(Paragraph(
            f"Generado el {fecha_str}",
            ParagraphStyle("sub", parent=estilos["Normal"], fontSize=10,
                           textColor=COLOR_GRIS, alignment=TA_CENTER)
        ))
        elementos.append(Spacer(1, 0.5*cm))

        # Estadísticas resumen
        datos_stats = [
            ["Total de productos activos", str(estadisticas.get("total_productos", 0))],
            ["Valor total del inventario", f"${estadisticas.get('valor_inventario', 0):,.2f}"],
            ["Productos con stock bajo", str(estadisticas.get("productos_stock_bajo", 0))],
            ["Servicio más vendido", estadisticas.get("servicio_mas_vendido", "N/A")],
        ]
        tabla_stats = Table(datos_stats, colWidths=[10*cm, 6*cm])
        tabla_stats.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), COLOR_FONDO),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_GRIS),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        elementos.append(tabla_stats)
        elementos.append(Spacer(1, 0.5*cm))

        # Tabla de productos
        elementos.append(Paragraph("Detalle de Inventario", ParagraphStyle(
            "h2", parent=estilos["Heading2"], textColor=COLOR_SECUNDARIO
        )))
        elementos.append(HRFlowable(width="100%", thickness=1, color=COLOR_GRIS))
        elementos.append(Spacer(1, 0.2*cm))

        encabezados = ["Nombre", "Categoría", "Precio", "Stock", "Stock Min.", "Estado"]
        datos_tabla = [encabezados]
        for p in productos:
            stock = p.get("stock", 0)
            stock_min = p.get("stock_minimo", 5)
            if stock == -1:
                estado = "Servicio"
                stock_txt = "∞"
            elif stock <= stock_min:
                estado = "⚠ Bajo"
                stock_txt = str(stock)
            else:
                estado = "OK"
                stock_txt = str(stock)

            datos_tabla.append([
                p.get("nombre", "")[:30],
                p.get("categoria", "")[:15] or "General",
                f"${p.get('precio', 0):,.2f}",
                stock_txt,
                str(stock_min),
                estado,
            ])

        tabla = Table(datos_tabla, colWidths=[5.5*cm, 3*cm, 2.5*cm, 1.5*cm, 1.5*cm, 2*cm])
        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARIO),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_GRIS),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, COLOR_FONDO]),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("ALIGN", (2, 0), (-1, -1), "CENTER"),
        ]))
        elementos.append(tabla)

        doc.build(elementos)
        buffer.seek(0)
        return buffer.read()

    except Exception as e:
        logger.error(f"Error al generar reporte de inventario PDF: {e}")
        raise


def generar_reporte_contable_pdf(
    nombre_negocio: str,
    periodo: str,
    datos: Dict[str, Any],
    pagos: List[Dict[str, Any]],
) -> bytes:
    """
    Genera el reporte contable (diario/semanal/mensual) en PDF.

    Args:
        nombre_negocio: Nombre del negocio
        periodo: Descripción del período (ej: "Semana del 01/04 al 07/04/2024")
        datos: Estadísticas del período
        pagos: Lista de pagos del período

    Returns:
        bytes del PDF generado
    """
    try:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm,
                                topMargin=2*cm, bottomMargin=2*cm)
        estilos = getSampleStyleSheet()
        elementos = []

        # Título
        elementos.append(Paragraph(
            f"Reporte Contable - {nombre_negocio}",
            ParagraphStyle("tit", parent=estilos["Title"], fontSize=18,
                           textColor=COLOR_PRIMARIO, alignment=TA_CENTER)
        ))
        elementos.append(Paragraph(
            periodo,
            ParagraphStyle("per", parent=estilos["Normal"], fontSize=11,
                           textColor=COLOR_GRIS, alignment=TA_CENTER)
        ))
        elementos.append(Spacer(1, 0.5*cm))
        elementos.append(HRFlowable(width="100%", thickness=2, color=COLOR_PRIMARIO))
        elementos.append(Spacer(1, 0.3*cm))

        # Resumen financiero
        elementos.append(Paragraph("Resumen Financiero", ParagraphStyle(
            "h2", parent=estilos["Heading2"], textColor=COLOR_SECUNDARIO
        )))

        resumen = [
            ["Ingresos Totales", f"${datos.get('total_ingresos', 0):,.2f}"],
            ["Total de Citas", str(datos.get("total_citas", 0))],
            ["Citas Completadas", str(datos.get("citas_completadas", 0))],
            ["Citas Canceladas", str(datos.get("citas_canceladas", 0))],
            ["Comisiones Generadas", f"${datos.get('comisiones_totales', 0):,.2f}"],
        ]
        tabla_res = Table(resumen, colWidths=[9*cm, 5*cm])
        tabla_res.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), COLOR_FONDO),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_GRIS),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("TEXTCOLOR", (1, 0), (1, 0), COLOR_ACENTO),
            ("FONTNAME", (1, 0), (1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (1, 0), (1, 0), 13),
        ]))
        elementos.append(tabla_res)
        elementos.append(Spacer(1, 0.5*cm))

        # Detalle de pagos
        if pagos:
            elementos.append(Paragraph("Detalle de Transacciones", ParagraphStyle(
                "h2", parent=estilos["Heading2"], textColor=COLOR_SECUNDARIO
            )))
            elementos.append(HRFlowable(width="100%", thickness=1, color=COLOR_GRIS))
            elementos.append(Spacer(1, 0.2*cm))

            enc_pagos = ["#", "Fecha", "Cliente", "Concepto", "Monto", "Estado"]
            datos_pagos = [enc_pagos]
            for p in pagos[:50]:  # Máximo 50 transacciones por página
                datos_pagos.append([
                    str(p.get("id", "")),
                    p.get("fecha", "")[:10] if p.get("fecha") else "",
                    str(p.get("cliente_nombre", ""))[:20],
                    str(p.get("concepto", ""))[:25],
                    f"${p.get('monto', 0):,.2f}",
                    p.get("estado", ""),
                ])

            tabla_pagos = Table(datos_pagos, colWidths=[1*cm, 2.5*cm, 4*cm, 4.5*cm, 2.5*cm, 2*cm])
            tabla_pagos.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARIO),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, COLOR_GRIS),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, COLOR_FONDO]),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            elementos.append(tabla_pagos)

        doc.build(elementos)
        buffer.seek(0)
        return buffer.read()

    except Exception as e:
        logger.error(f"Error al generar reporte contable PDF: {e}")
        raise
