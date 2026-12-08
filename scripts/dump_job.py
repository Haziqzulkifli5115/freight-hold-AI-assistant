import sqlite3, sys, json
sys.path.insert(0, '.')
from fha import config
con = sqlite3.connect(config.EVIDENCE_DB); con.row_factory = sqlite3.Row
for job in sys.argv[1:]:
    print('='*20, job)
    print(dict(con.execute('select * from jobs where job_no=?', (job,)).fetchone()))
    for t in ('containers', 'customs', 'permits', 'tracker'):
        for r in con.execute(f'select * from {t} where job_no=?', (job,)):
            d = dict(r); d.pop('src', None); print(t, d)
    for r in con.execute("select code,description,amount_myr,posted from charges where job_no=? and code in ('DEM','DET','STO','CRD')", (job,)):
        print('charge', tuple(r))
    for r in con.execute('select e.date,e.kind,e.subject,e.body,l.via,l.conflict from emails e join email_links l on l.email_id=e.id where l.job_no=? order by e.date', (job,)):
        b = r['body'].split('Best regards')[0].replace('\n', ' ')[:220]
        print(f"  {r['date']} {r['kind']:18s} [{r['via']}{' CONFLICT' if r['conflict'] else ''}] {b}")
    for r in con.execute('select d.id,d.doc_type,d.confidence,d.fields from documents d join doc_links l on l.doc_id=d.id where l.job_no=?', (job,)):
        print('  doc', r['id'], r['doc_type'], r['confidence'], r['fields'][:200])
