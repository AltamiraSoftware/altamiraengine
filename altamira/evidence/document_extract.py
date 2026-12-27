"""Bounded local text extraction, never stored or sent to AI until reviewed."""
import base64,io,os,re,shutil,subprocess,tempfile,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from altamira.core import engine as e
from altamira.evidence import client_documents as docs

MAX_BYTES=3*1024*1024
def _docx(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist()
            if len(infos)>500 or sum(x.file_size for x in infos)>15*1024*1024:raise e.Problem('DOCX demasiado grande al descomprimir.')
            matches=[i for i in infos if i.filename=='word/document.xml']
            if len(matches)!=1 or matches[0].file_size>2*1024*1024:raise e.Problem('Documento DOCX no verificable.')
            xml=z.read(matches[0]).decode('utf-8-sig')
            if re.search(r'<!\s*(DOCTYPE|ENTITY)',xml,re.I):raise e.Problem('XML con entidades no permitido.')
            tree=ET.fromstring(xml)
            w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            return '\n'.join(''.join(n.text or '' for n in p.iter(w+'t')) for p in tree.iter(w+'p'))
    except (zipfile.BadZipFile,RuntimeError,ET.ParseError,ValueError,NotImplementedError,UnicodeError):raise e.Problem('DOCX no interpretable.') from None

def _pdf(raw):
    if not raw.startswith(b'%PDF-'):raise e.Problem('PDF inválido.')
    pdf=shutil.which('pdftotext');limit=shutil.which('prlimit')
    if not pdf or not limit:raise e.Problem('Instala poppler-utils y util-linux para extracción PDF local.')
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/'input.pdf';out=Path(tmp)/'output.txt';src.write_bytes(raw)
        try:
            subprocess.run([limit,'--as=536870912','--fsize=1048576','--cpu=10','--',pdf,'-enc','UTF-8',str(src),str(out)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},cwd=tmp,check=True,timeout=12)
            if out.stat().st_size>160000:raise e.Problem('Divide el PDF en documentos más pequeños.')
            return out.read_text(encoding='utf-8')
        except (OSError,subprocess.SubprocessError,UnicodeError):raise e.Problem('No se pudo extraer el PDF. Puede estar cifrado, escaneado o exceder los límites.') from None

def extract(body):
    if body.get('reviewed') is not True:raise e.Problem('Confirma que el archivo no contiene datos personales, clínicos ni secretos antes de extraer.')
    kind=body.get('kind');data=body.get('data')
    if kind not in ('pdf','docx') or not isinstance(data,str) or len(data)>4*MAX_BYTES//3+8:raise e.Problem('Formato o tamaño inválido (máximo 3 MiB).')
    try:raw=base64.b64decode(data,validate=True)
    except ValueError:raise e.Problem('Archivo no interpretable.') from None
    if not 0<len(raw)<=MAX_BYTES:raise e.Problem('Archivo demasiado grande o vacío.')
    text=_pdf(raw) if kind=='pdf' else _docx(raw)
    text=docs._safe(text.replace('\x0c','\n').strip())
    if not text.strip():raise e.Problem('No hay texto extraíble. Usa OCR local y revisa el resultado antes de adjuntar.')
    if len(text)>docs.MAX_CHARS:raise e.Problem('Divide el texto: máximo 40.000 caracteres.')
    return {'text':text,'note':'Extracción de texto local. Revisa omisiones y formato antes de guardar; no se ha almacenado ni enviado a IA.'}
