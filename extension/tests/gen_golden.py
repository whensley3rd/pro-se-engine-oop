import csv, io, json, sys
sys.path.insert(0, ".")
from datetime import date
from src.features import docket as D
from src.features import _docket_documents as DD
from src.features import _docket_files as F

out = {}
idents = [
    {"identity": {"event.Documents.0.DocumentID": 123, "x.DocumentVersionID": "abc"}},
    {"identity": {"doc.AttachmentID": "A1", "doc.DocumentID": "D1", "event.EventID": 9}},
    {"identity": {"file.FileID": "é-ü"}},
    {"identity": {"event.EventID": "77"}},
    {"href": "https://portal-nc.tylertech.cloud/Portal/DocumentViewer/DisplayDoc?documentID=XyZ%2B1&caseNum=21CVS1"},
    {"href": "https://p/Portal/document/12345"},
    {"href": "", "event_index": "42", "event_document_count": 1, "section": "#hearings"},
    {"href": "", "event_index": "42", "event_document_count": 2, "section": ""},
    {"href": "", "event_index": "7", "event_document_count": 1, "section": "#case-events"},
]
out["identity"] = [{"item": i, "id": DD._identity(i)} for i in idents]

evs = (D.DocketEvent("3", date(2026,1,2), "Motion – Café | x", "Smith, J", "JUDGE A", "01/02/2026 10:00 AM"),
       D.DocketEvent("", None, "", "", "", ""))
out["dump_events"] = D._dump_events(evs)
det = D._CaseDetail("21CVS1", " Style é ", " Civil ", "03/31/2026 · Pending", "3/4/2026", " Wake ", " J ", evs)
out["normalise"] = {"detail": {"case_number": "21CVS1", "style": " Style é ", "case_type": " Civil ", "status": "03/31/2026 · Pending", "filed_date": "3/4/2026", "location": " Wake ", "judge": " J ",
    "events": [{"index": "3", "event_date": "2026-01-02", "description": "Motion – Café | x", "filing_party": "Smith, J", "judicial_officer": "JUDGE A", "created_text": "01/02/2026 10:00 AM"},
               {"index": "", "event_date": "", "description": "", "filing_party": "", "judicial_officer": "", "created_text": ""}]},
    "result": D._normalise(det)}

titles = [("1/5/2026","Order","Order on motion"),("10/15/2026","Motion","to dismiss"),("10/15/2026","Notice","") ,("bad","Order","x"),("1/5/2026","","x"),("1/5/2026","  Order   of  Court ","  desc  ")]
out["event_title"] = [{"args": list(t), "result": F._event_title(*t)} for t in titles]
out["case_title"] = [{"args": [F._event_title(*titles[0]), "21CVS1"], "result": F._case_title(F._event_title(*titles[0]), "21CVS1")},
                     {"args": ["", "21CVS1"], "result": F._case_title("", "21CVS1")}]
fn = [("Complaint.pdf","2026-01-05 Case No. 21CVS1 Order","application/pdf"),
      ("a/b"+chr(92)+"c:d?.PDF","","application/pdf"),
      ("noext","2026-01-05 Case No. 1 X","application/pdf"),
      ("noext","","image/png"),
      ("x.tar.gz","",""),("CON","","application/octet-stream"),
      (".hidden","","application/zip"),("name.","","text/plain"),
      ("report.verylongextension123456","t","")]
out["filename"] = [{"args": list(a), "result": F._filename(*a)} for a in fn]
out["safe_stem"] = [{"arg": s, "result": F._safe_stem(s)} for s in ["con","NUL","a<b>c","  .x. ","x"*200, "COM3", "lpt9"]]
out["sanitize"] = [{"arg": s, "result": D._sanitize(s)} for s in ["21CVS 002048-910", "a/b:c  d", "  x\ty "]]
parts = {"document_id":"AbC+/=", "node_id":"12", "case_id":"34", "doc_type_id":"5", "is_version_id": False,
         "doc_type":"Order (Final)", "doc_name":"Doc é!'*()~", "event_name":"Motion & Co"}
out["viewer_url"] = {"base":"https://portal-nc.tylertech.cloud/Portal","case":"21CVS1","parts":parts,"result":DD._viewer_url("https://portal-nc.tylertech.cloud/Portal","21CVS1",parts)}
buf = io.StringIO(newline="")
w = csv.DictWriter(buf, fieldnames=F._INDEX_FIELDS, extrasaction="ignore")
w.writeheader()
row = {"CaseNumber":"21CVS1","County":"Wake","Caption":"Smith, \"J\" v. Doe","Category":"Docket","Description":"Line1\nLine2","LocalPath":"C:"+chr(92)+"x"}
w.writerow({f: row.get(f, "") for f in F._INDEX_FIELDS})
out["csv"] = {"row": row, "text": buf.getvalue()}
out["parse_date"] = [{"arg": s, "result": (lambda d: d.isoformat() if d else None)(D._parse_portal_date(s))} for s in ["3/4/2026","03/31/2026 · Pending","2026-02-30","2026-02-03T10:00","13/1/2026","", "x"]]
out["status"] = [{"arg": s, "result": D._resolve_status(s)} for s in ["Pending","pend","Disposed - Other",""," ","nope","dvold"]]
json.dump(out, open("extension/tests/golden.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(json.dumps(out)))
