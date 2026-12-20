import hashlib
import re
import tempfile
import zipfile
from pathlib import Path
from .config import settings as s

class DocumentError(Exception):
    pass

def safe_path(key):
    path = (s.storage / key).resolve()
    if not path.is_relative_to(s.storage):
        raise DocumentError("Invalid storage reference.")
    return path

def save_document(upload):
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in {".pdf",".docx"}:
        raise DocumentError("Only PDF and DOCX are supported.")
    s.storage.mkdir(parents=True,exist_ok=True)
    h = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(dir=s.storage,delete=False,suffix=".tmp") as tmp:
        p = Path(tmp.name)
        try:
            while chunk := upload.file.read(1024*1024):
                size += len(chunk)
                if size > s.max_mb*1024*1024:
                    raise DocumentError("File is too large.")
                h.update(chunk); tmp.write(chunk)
        except Exception:
            tmp.close(); p.unlink(missing_ok=True); raise
    try:
        if not size:
            raise DocumentError("Empty file.")
        with p.open("rb") as f:
            header=f.read(5)
        if suffix==".pdf":
            if header!=b"%PDF-": raise DocumentError("Invalid PDF.")
            mime="application/pdf"
        else:
            if not zipfile.is_zipfile(p): raise DocumentError("Invalid DOCX.")
            with zipfile.ZipFile(p) as z:
                if "word/document.xml" not in z.namelist() or sum(x.file_size for x in z.infolist())>100*1024*1024:
                    raise DocumentError("Invalid or too large decompressed DOCX.")
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        sha=h.hexdigest()
        key=f"cv/{sha[:2]}/{sha}{suffix}"
        dest=safe_path(key); dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.exists(): p.replace(dest)
        return dict(sha=sha, key=key, mime=mime, size=size, name=Path((upload.filename or "cv").replace("\\","/")).name[:255])
    finally:
        p.unlink(missing_ok=True)

def extract_text(doc):
    path=safe_path(doc["storage_key"])
    try:
        if path.suffix==".pdf":
            import fitz
            with fitz.open(path) as pdf:
                if pdf.needs_pass:
                    raise DocumentError("Password-protected PDF.")
                if len(pdf)>s.max_pages:
                    raise DocumentError("PDF exceeds page limit.")
                pages=[]
                for i,page in enumerate(pdf):
                    text=page.get_text("text")
                    if len(text.strip())<20:
                        try: text=page.get_text(textpage=page.get_textpage_ocr(language="eng",dpi=150,full=True))
                        except Exception: pass
                        if len(text.strip())<20 and page.get_images():
                            raise DocumentError(f"Page {i+1} is an unreadable scan. Install Tesseract OCR and retry.")
                    if text.strip():
                        pages.append(f"[Page {i+1}]\n{text}")
                    if sum(map(len,pages))>s.max_chars: raise DocumentError("CV text exceeds configured character limit.")
                content="\n".join(pages)
                count=len(pdf)
        else:
            from docx import Document
            d=Document(path)
            parts=[p.text for p in d.paragraphs if p.text.strip()]
            for t in d.tables:
                parts += [" | ".join(c.text for c in row.cells) for row in t.rows]
            for section in d.sections:
                parts += [p.text for p in section.header.paragraphs if p.text.strip()]
                parts += [p.text for p in section.footer.paragraphs if p.text.strip()]
            content="\n".join(parts); count=None
        if len(content.strip())<20:
            raise DocumentError("No readable text. Install Tesseract OCR or upload a text-based CV.")
        if len(content)>s.max_chars: raise DocumentError("CV text exceeds configured character limit.")
        return content,count
    except DocumentError: raise
    except Exception: raise DocumentError("Cannot read CV document.") from None

EMAIL_RE=re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
PHONE_RE=re.compile(r"(?<!\w)(?:\+?\d[\d() .-]{7,}\d)(?!\w)")
def is_year_range(value):
    return bool(re.fullmatch(r"(?:19|20)\d{2}\s*-\s*(?:19|20)\d{2}",value.strip()))

def is_phone_candidate(value):
    # Eight-digit year ranges (e.g. 2022 - 2026) are not phone numbers.
    # Keep these dates intact for experience and education evidence.
    return 9<=len(re.sub(r"\D","",value))<=16 and not is_year_range(value)

def contact_source(field):
    """Recognize ordinary candidate contact columns even when the owner
    did not manually configure a local contact source."""
    if field.get("profile_source_key"):return field["profile_source_key"]
    aliases={
        "full_name":{"name","fullname","candidatename","candidatefullname","applicantname","applicantfullname"},
        "email":{"email","emailaddress","mail","mailaddress","candidateemail","candidateemailaddress","applicantemail"},
        "phone":{"phone","phonenumber","mobile","mobilenumber","contactnumber","contactphone","telephone","cellphone","candidatephone","applicantphone"},
    }
    names={re.sub(r"[^a-z0-9]","",str(field.get(key,"")).lower()) for key in ("field_key","field_label")}
    for key,labels in aliases.items():
        if names & labels:return key
    return None

def local_contacts(text):
    email=EMAIL_RE.search(text)
    phones=PHONE_RE.findall(text)
    phone=next((p for p in phones if is_phone_candidate(p)),None)
    name=None
    for line in text.splitlines()[:12]:
        line=line.strip()
        if line.lower().startswith("name:"):
            name=line[5:].strip()[:250] or None;break
        if 2<=len(line.split())<=5 and len(line)<80 and all(c.isalpha() or c in " .'-" for c in line) and not re.search(r"resume|curriculum|vitae|profile|engineer|developer|manager|summary|contact",line,re.I):
            name=line;break
    return {"full_name":name,"email":email.group(0)[:254] if email else None,"phone":phone[:80] if phone else None}

def redact_contacts(text, contacts):
    if contacts.get("full_name"):
        text=re.sub(re.escape(contacts["full_name"]), "[NAME]",text, flags=re.I)
    text=EMAIL_RE.sub("[EMAIL]",text)
    text=PHONE_RE.sub(lambda match:match.group() if is_year_range(match.group()) else "[PHONE]",text)
    return text
