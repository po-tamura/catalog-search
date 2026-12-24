import unittest
from sync_catalog_dev import build, key, candidate_digest, verify_candidate

def page(i, approval=None):
    def txt(s): return [{'plain_text':s}]
    return {'properties':{
        'DriveファイルID':{'rich_text':txt(i)},
        'カタログ名':{'title':txt('Catalog')},
        'メーカー':{'rich_text':txt('Maker')},
        '備考':{'rich_text':[]},
        '公開可否':{'select':{'name':approval} if approval else None},
        '整理区分':{'select':{'name':'継続掲載'}},
        'PDFリンク':{'url':'https://drive.google.com/file/d/'+i+'/view'},
        '製品分野':{'multi_select':[]},'使用部位・対象':{'multi_select':[]},
        '資料種別':{'multi_select':[]},'状態':{'select':{'name':'最新'}},
        'ファイルサイズ（bytes）':{'number':100}}}

class SyncTests(unittest.TestCase):
    def setUp(self):
        self.legacy={'id_'+str(i) for i in range(615)}
        self.pages=[page(i) for i in sorted(self.legacy)]
        self.old=build([],self.pages,self.legacy)
        self.old[0]['id']=self.old[0]['id'].replace('_',chr(92)+'_')
        self.ident=key(self.old[0]['id'])
        self.p=self.pages[0]['properties']
    def approval(self,v):
        self.p['公開可否']['select']={'name':v} if v else None
    def test_rename(self):
        self.approval('公開可')
        self.p['カタログ名']['title']=[{'plain_text':'Renamed'}]
        self.assertEqual(build(self.old,self.pages,self.legacy)[0]['title'],'Renamed')
    def test_approve_existing_ampersand(self):
        self.old[0]['title']='Fior & Gentz Catalog'
        self.old[0]['maker']='Fior & Gentz'
        self.p['カタログ名']['title']=[{'plain_text':self.old[0]['title']}]
        self.p['メーカー']['rich_text']=[{'plain_text':self.old[0]['maker']}]
        self.approval('公開可')
        result=build(self.old,self.pages,self.legacy)
        self.assertEqual(result[0]['title'],self.old[0]['title'])
        self.assertEqual(result[0]['maker'],self.old[0]['maker'])
    def test_approve_changed_ampersand_rejected(self):
        self.approval('公開可')
        self.p['カタログ名']['title']=[{'plain_text':'New & changed'}]
        with self.assertRaisesRegex(RuntimeError,'Unsafe public text'):
            build(self.old,self.pages,self.legacy)
    def test_approve_existing_markup_rejected(self):
        self.old[0]['title']='<script>'
        self.p['カタログ名']['title']=[{'plain_text':'<script>'}]
        self.approval('公開可')
        with self.assertRaises(RuntimeError):
            build(self.old,self.pages,self.legacy)
    def test_retire_restore(self):
        self.approval('公開対象外')
        reduced=build(self.old,self.pages,self.legacy)
        self.assertEqual(len(reduced),614)
        ledger={self.ident:self.old[0]['id']}
        self.approval(None)
        self.assertEqual(len(build(reduced,self.pages,self.legacy,ledger)),614)
        self.approval('公開可')
        restored=build(reduced,self.pages,self.legacy,ledger)
        self.assertEqual(next(r['id'] for r in restored if key(r['id'])==self.ident),self.old[0]['id'])
    def test_pending_existing(self):
        self.approval('承認待ち')
        with self.assertRaises(RuntimeError): build(self.old,self.pages,self.legacy)
    def test_missing(self):
        with self.assertRaises(RuntimeError): build(self.old,self.pages[1:],self.legacy)
    def test_duplicate(self):
        with self.assertRaises(RuntimeError): build(self.old,self.pages+[self.pages[0]],self.legacy)
    def test_new_pending(self):
        self.assertEqual(len(build(self.old,self.pages+[page('new','承認待ち')],self.legacy)),615)
    def test_new_approved(self):
        self.assertEqual(len(build(self.old,self.pages+[page('new','公開可')],self.legacy)),616)
    def test_deletion_candidate_removes_only_target(self):
        self.p['整理区分']['select']={'name':'削除候補'}
        self.approval('公開可')
        result=build(self.old,self.pages,self.legacy)
        self.assertEqual({key(r['id']) for r in result},self.legacy-{self.ident})
    def test_verified_legacy_title(self):
        self.p['カタログ名']['title']=[{'plain_text':'Corrected'}]
        self.assertEqual(build(self.old,self.pages,self.legacy)[0]['title'],'Catalog')
        result=build(self.old,self.pages,self.legacy,verified_titles={self.ident:'Corrected'})
        self.assertEqual(result[0]['title'],'Corrected')
        self.assertEqual(result[0]['maker'],self.old[0]['maker'])
    def test_verified_title_mismatch(self):
        with self.assertRaisesRegex(RuntimeError,'Verified title changed'):
            build(self.old,self.pages,self.legacy,verified_titles={self.ident:'Different'})
    def test_manifest_does_not_approve_new_row(self):
        result=build(self.old,self.pages+[page('new','承認待ち')],self.legacy,verified_titles={'new':'Catalog'})
        self.assertEqual(len(result),615)
    def test_preview_enforces_verified_manifest(self):
        self.p['カタログ名']['title']=[{'plain_text':'Changed after review'}]
        with self.assertRaisesRegex(RuntimeError,'Verified title changed'):
            build(self.old,self.pages,self.legacy,verified_titles={self.ident:'Reviewed'},preview_titles=True)
    def test_preview_titles(self):
        self.p['カタログ名']['title']=[{'plain_text':'Corrected'}]
        result=build(self.old,self.pages+[page('new','承認待ち')],self.legacy,preview_titles=True)
        self.assertEqual(result[0]['title'],'Corrected')
        self.assertEqual(result[0]['maker'],self.old[0]['maker'])
        self.assertEqual(len(result),615)
    def test_preview_unsafe_title_preserves_previous(self):
        self.p['カタログ名']['title']=[{'plain_text':'A & B'}]
        result=build(self.old,self.pages,self.legacy,preview_titles=True)
        self.assertEqual(result[0]['title'],'Catalog')
    def test_preview_unsafe_approved_title_fails(self):
        self.approval('公開可')
        self.p['カタログ名']['title']=[{'plain_text':'<script>'}]
        with self.assertRaises(RuntimeError):
            build(self.old,self.pages,self.legacy,preview_titles=True)
    def test_preview_does_not_restore_deleted(self):
        self.p['整理区分']['select']={'name':'削除候補'}
        self.assertEqual(len(build(self.old,self.pages,self.legacy,preview_titles=True)),614)
    def test_preview_maker(self):
        self.p['メーカー']['rich_text']=[{'plain_text':'New Maker'}]
        self.assertEqual(build(self.old,self.pages,self.legacy)[0]['maker'],'Maker')
        self.assertEqual(build(self.old,self.pages,self.legacy,preview_titles=True)[0]['maker'],'New Maker')
    def test_preview_unsafe_maker(self):
        self.p['メーカー']['rich_text']=[{'plain_text':'<script>'}]
        self.assertEqual(build(self.old,self.pages,self.legacy,preview_titles=True)[0]['maker'],'Maker')
        self.approval('公開可')
        with self.assertRaises(RuntimeError):
            build(self.old,self.pages,self.legacy,preview_titles=True)
    def test_preview_maker_does_not_restore_deleted(self):
        self.p['メーカー']['rich_text']=[{'plain_text':'New Maker'}]
        self.p['整理区分']['select']={'name':'削除候補'}
        self.assertEqual(len(build(self.old,self.pages,self.legacy,preview_titles=True)),614)
    def test_bad_link(self):
        self.p['PDFリンク']['url']='https://example.com'
        with self.assertRaises(RuntimeError): build(self.old,self.pages,self.legacy)

class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{'id':'a','title':'Catalog'},{'id':'b','title':'Other'}]
        self.digest=candidate_digest(self.rows)
    def test_exact_approval(self):
        verify_candidate(self.rows,self.digest)
        self.assertEqual(candidate_digest([{'title':'Catalog','id':'a'},self.rows[1]]),self.digest)
    def test_missing_or_invalid_approval(self):
        for value in (None,'','invalid','0'*64):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                verify_candidate(self.rows,value)
    def test_changed_title(self):
        with self.assertRaises(RuntimeError):
            verify_candidate([{'id':'a','title':'Renamed'},self.rows[1]],self.digest)
    def test_added_or_removed(self):
        for rows in (self.rows+[{'id':'c'}],self.rows[:1]):
            with self.assertRaises(RuntimeError):
                verify_candidate(rows,self.digest)
    def test_changed_metadata(self):
        with self.assertRaises(RuntimeError):
            verify_candidate([dict(self.rows[0],maker='New'),self.rows[1]],self.digest)

if __name__=='__main__': unittest.main()
