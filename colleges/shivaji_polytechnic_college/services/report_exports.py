"""Exports receive already-authorized report rows; user text is never a formula."""
import io
from xml.sax.saxutils import escape
from django.http import FileResponse


def export_report(kind, filename, title, columns, rows):
    if kind=='xlsx':
        from openpyxl import Workbook
        book=Workbook(); sheet=book.active; sheet.title='Report'; sheet.append(columns)
        for row in rows:
            sheet.append([str(value) if value is not None else '' for value in row])
            for cell in sheet[sheet.max_row]:
                cell.data_type='s'
        sheet.freeze_panes='A2'; sheet.auto_filter.ref=sheet.dimensions
        stream=io.BytesIO(); book.save(stream); stream.seek(0)
        response=FileResponse(stream,as_attachment=True,filename=filename+'.xlsx',content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    elif kind=='pdf':
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        styles=getSampleStyleSheet(); stream=io.BytesIO()
        story=[Paragraph(escape(title),styles['Title']),Paragraph('LMS learning analytics. Not official academic examination results.',styles['Normal']),Spacer(1,14)]
        for row in rows:
            # Separate each field so long feedback/names wrap across pages safely.
            for label,value in zip(columns,row):
                story.append(Paragraph(escape(f'{label}: {value if value is not None else "-"}'),styles['Normal']))
            story.append(Spacer(1,12))
        SimpleDocTemplate(stream).build(story); stream.seek(0)
        response=FileResponse(stream,as_attachment=True,filename=filename+'.pdf',content_type='application/pdf')
    else:
        return None
    response['Cache-Control']='private, no-store'
    response['X-Content-Type-Options']='nosniff'
    return response
