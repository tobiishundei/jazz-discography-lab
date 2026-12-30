"""Stage 12-D: gallery projection and end-to-end local web operations."""
from contextlib import closing
from pathlib import Path
from io import BytesIO
import hashlib
import json
import tempfile
import unittest

from jdl.media_research.gallery import media_snapshot, matched_recordings, project_gallery
from jdl.media_research import MediaRepository, MediaResearchError, StaleRecordingError
from jdl.paths import resolve_paths
from jdl.storage import connect_database


class GalleryProjectionTests(unittest.TestCase):
    def test_exact_hash_deduplication_review_and_missing_counts(self):
        def ref(n, digest, rid):
            return dict(reference_id=n, source_document_id="s", source_snapshot_id="snap",
                        payload_sha256=digest, recording_id=rid)
        references=[ref(1,"v1","r1"),ref(2,"v1","r2"),ref(3,"old","r1"),ref(4,"v1","r3")]
        snapshot=dict(editions=[dict(edition_id=i,title="Same title") for i in (1,2,3)],
            edition_tracks=[dict(track_id=i,edition_id=eid) for i,eid in ((1,1),(2,1),(3,2),(4,3),(5,None))],
            recording_references=references,artworks=[dict(artwork_id=1,edition_id=1,is_primary=0),
                                                    dict(artwork_id=2,edition_id=1,is_primary=1)],
            recording_media_links=[
                dict(reference_id=rid,track_id=track,confirmation=confirmation)
                for rid,track,confirmation in ((1,1,"confirmed"),(1,2,"confirmed"),
                  (2,3,"needs_review"),(3,4,"confirmed"),(4,5,"confirmed"))])
        matched={("s","snap","v1",rid) for rid in ("r1","r2","r3","r4")}
        result=project_gallery(snapshot,matched)
        self.assertEqual([e["edition_id"] for e in result["cards"]],[1,2])
        self.assertEqual(result["cards"][0]["confirmed_count"],1)
        self.assertEqual(result["cards"][0]["artwork"]["artwork_id"],2)
        self.assertEqual(result["cards"][1]["review_count"],1)
        self.assertEqual(result["matched_count"],4)
        self.assertEqual(result["unlinked_count"],1)
        self.assertEqual(result["review_only_count"],1)
        self.assertEqual(result["unassigned_count"],1)
        self.assertEqual(len(project_gallery(snapshot)["cards"]),3)

    def fixture(self):
        from test_search import RecordingBlockTests
        f=RecordingBlockTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def test_projection_before_search_paging(self):
        from jdl.search import search_recordings
        f=self.fixture()
        day=f.date(1)
        f.table(3,1,day,f.people(2,"Example musician"),205)
        db=f.search_db()
        f.store_search_fixture(db,"a",1)
        paged=search_recordings(db,page=1,page_size=25)
        self.assertEqual(len(paged.items),25)
        self.assertNotIn("payload_sha256",paged.items[0])
        keys=search_recordings(db,page_size=25,result_projection=lambda items:matched_recordings(items,"recordings"))
        self.assertEqual(len(keys),205)
        self.assertTrue(any(k[-1]=="s-t1-r205" for k in keys))
        self.assertTrue(all(len(k[2])==64 for k in keys))

    def test_session_projection_respects_block_and_title(self):
        from jdl.search import search_sessions
        f=self.fixture()
        f.populate_search_blocks()
        db=f.search_db()
        f.store_search_fixture(db,"a",1)
        f.store_search_fixture(db,"disabled",2,enabled=False)
        result=search_sessions(db,personnel_names=["Tadd Dameron"],
            result_projection=lambda items:matched_recordings(items,"sessions"))
        self.assertEqual(len(result),7)
        self.assertTrue(all(k[0]=="a" and k[-1].startswith("s-t1-") for k in result))
        result=search_sessions(db,personnel_names=["Tadd Dameron"],recording_title="Track 2",
            result_projection=lambda items:matched_recordings(items,"sessions"))
        self.assertEqual({k[-1] for k in result},{"s-t1-r2"})

    def test_corrupt_core_hash_refuses_projection(self):
        from jdl.search import search_recordings, SearchError
        f=self.fixture()
        f.populate_search_blocks()
        db=f.search_db()
        f.store_search_fixture(db,"a",1)
        with closing(connect_database(db,read_only=False)) as core:
            core.execute("UPDATE common_json_documents SET payload_sha256=?",("0"*64,))
        with self.assertRaises(SearchError):
            search_recordings(db,result_projection=lambda items:matched_recordings(items,"recordings"))

    def test_missing_sidecar_snapshot_no_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo=MediaRepository(resolve_paths(library_root=Path(tmp)))
            self.assertEqual(media_snapshot(repo)["editions"],[])
            self.assertFalse(repo.path.exists())

    def test_atomic_linked_track_creation_and_rollback(self):
        from test_media_research import MediaResearchTests
        f=MediaResearchTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.repo.initialize()
        before=f.core.read_bytes()
        ref=dict(source_document_id=f.source_id,artifact_id=1,payload_sha256=f.payload_sha,
                 recording_id=f.recording_id,confirmation="confirmed")
        with self.assertRaises(MediaResearchError):
            f.repo.create_linked_track(title="Bad",new_edition="Bad release",media=("external_url","file:///tmp/x"),**ref)
        self.assertEqual(f.repo.list_editions(),[])
        self.assertEqual(f.repo.list_tracks(),[])
        self.assertEqual(f.repo.list_references(),[])
        track,link=f.repo.create_linked_track(title="Track",new_edition="Album",media=("physical","Shelf"),**ref)
        self.assertEqual(f.repo.list_tracks()[0]["track_id"],track)
        self.assertEqual(f.repo.list_links()[0]["link_id"],link)
        self.assertEqual(f.repo.list_media()[0]["track_id"],track)
        self.assertEqual(f.core.read_bytes(),before)

    def test_stale_linked_track_rolls_back_new_edition(self):
        from test_media_research import MediaResearchTests
        f=MediaResearchTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.repo.initialize()
        f.artifact(2,active=True,version=2)
        with self.assertRaises(StaleRecordingError):
            f.repo.create_linked_track(title="Track",new_edition="Album",
                source_document_id=f.source_id,artifact_id=1,payload_sha256=f.payload_sha,
                recording_id=f.recording_id,confirmation="confirmed")
        self.assertEqual(f.repo.list_editions(),[])
        self.assertEqual(f.repo.list_tracks(),[])


class MediaWebTests(unittest.TestCase):
    BASE="http://127.0.0.1"

    def setUp(self):
        try:
            from jdl.web.app import create_app
            from common_json_fixtures import ReviewFixture
        except ModuleNotFoundError as exc:
            if exc.name in ("flask","werkzeug","jinja2","bs4"):
                self.skipTest("Web dependencies unavailable in verification runtime")
            raise
        from jdl.storage import initialize_database, import_document
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.paths=resolve_paths(library_root=self.root)
        initialize_database(self.paths.database_path)
        fixture=ReviewFixture();fixture.setUp()
        self.doc=fixture.convert()
        self.doc["source_snapshots"][0]["media_type"]="text/html"
        source=self.root/"fixture.json"
        source.write_text(json.dumps(self.doc),encoding="utf-8")
        result=import_document(self.paths.database_path,source)
        self.assertEqual(result.status,"imported_new_source",result)
        self.original=self.paths.database_path.read_bytes()
        self.ref=dict(source_id=self.doc["sources"][0]["source_document_id"],
                      record_id=self.doc["recordings"][0]["recording_id"],artifact=1)
        self.ref["payload_sha256"]=result.payload_sha256
        self.repo=MediaRepository(self.paths)
        app=create_app(paths=self.paths)
        app.testing=True
        self.client=app.test_client()
        with self.client.session_transaction(base_url=self.BASE) as session:
            session["csrf"]="fixture-token"

    def get(self,path,**kw):
        return self.client.get(path,base_url=self.BASE,**kw)

    def post(self,path,**data):
        return self.client.post(path,base_url=self.BASE,data=dict(csrf="fixture-token",**data))

    def add_link(self):
        result=self.post("/media/link",mode="new",title="Synthetic track",new_edition="Synthetic edition",
                         kind="physical",locator="Shelf 1",confirmation="confirmed",**self.ref)
        self.assertEqual(result.status_code,303,result.get_data(as_text=True))
        return result

    def test_old_registration_address_opens_the_recording_page(self):
        response=self.get("/media/link",query_string=self.ref)
        self.assertEqual(response.status_code,302)
        self.assertIn("/recordings/detail?",response.location)
        self.assertTrue(response.location.endswith("#register-source"))
        self.assertFalse(self.repo.path.exists())

    def test_readonly_pages_bilingual_no_initialization(self):
        for lang in ("ja","en"):
            self.client.set_cookie("jdl_language",lang,domain="127.0.0.1")
            for path,args in (("/media",{}),("/media/gallery",{}),("/recordings/detail",self.ref),
                              ("/recordings",dict(page=1)),
                              ("/sessions",dict(page=1))):
                response=self.get(path,query_string=args)
                self.assertEqual(response.status_code,200,(path,lang,response.get_data(as_text=True)))
        self.assertFalse(self.repo.path.exists())
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_link_and_gallery_search_flow(self):
        result=self.add_link()
        response=self.get(result.location)
        self.assertEqual(response.status_code,200)
        self.assertIn("Synthetic edition",response.get_data(as_text=True))
        for scope in ("recordings","sessions"):
            response=self.get("/media/gallery",query_string={"scope":scope})
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            self.assertIn("Synthetic edition",response.get_data(as_text=True))
        response=self.get("/recordings",query_string={"page":1})
        self.assertIn("/media/gallery?",response.get_data(as_text=True))
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_gallery_name_search_and_recording_filters(self):
        self.add_link()
        self.repo.create_edition("Unlinked release",artist="Example Artist",catalog_number="XY-100")
        def cards(**args):
            response=self.get("/media/gallery",query_string=args)
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            html=response.get_data(as_text=True)
            return html.split('class="media-gallery-grid"',1)[1]
        for args,linked,unlinked in (({},True,True),(dict(scope="",title=""),True,True),
                                     (dict(q="xy-100"),False,True),(dict(q="synthetic"),True,False),
                                     (dict(scope="recordings"),True,False),
                                     (dict(scope="",title="no such recording"),False,False)):
            with self.subTest(args=args):
                html=cards(**args)
                self.assertEqual("Synthetic edition" in html,linked)
                self.assertEqual("Unlinked release" in html,unlinked)
        self.assertIn('href="/media/gallery"',self.get("/").get_data(as_text=True))
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_release_list_and_registration_with_many_entries(self):
        self.add_link()
        for number in range(45):
            self.repo.create_edition(f"Release {number:02d}")
        def page(**args):
            response=self.get("/media/gallery",query_string=dict(view="list",**args))
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            return response.get_data(as_text=True)
        def listed(**args):
            return page(**args).split('class="panel result media-editions"',1)[1].split('</section>',1)[0]
        self.assertIn("Release 00",listed())
        self.assertNotIn("Release 30",listed())
        self.assertIn("Release 30",listed(gallery_page=2))
        self.assertIn("Synthetic edition",listed(gallery_page=99))
        self.assertIn("Release 00",listed(gallery_page="invalid"))
        self.assertIn("gallery_page=2",page(q="release"))
        html=self.get("/media").get_data(as_text=True)
        for name in ("media-register","media-maintenance"):
            self.assertIn(f'<details class="panel result {name}">',html)
        for action in ("create_edition","create_track","register_artwork","purge_unused"):
            self.assertIn(f'name="action" value="{action}"',html)

    def test_registration_shortcuts_bilingual_and_read_only(self):
        for lang, label in (("ja","音源を登録"), ("en","Register audio source")):
            self.client.set_cookie("jdl_language",lang,domain="127.0.0.1")
            # Search results no longer carry a registration button; the recording page does.
            html=self.get("/recordings",query_string={"page":1}).get_data(as_text=True)
            self.assertNotIn("#register-source",html)
            response=self.get("/recordings/detail",query_string=self.ref)
            self.assertEqual(response.status_code,200)
            html=response.get_data(as_text=True)
            self.assertIn(label,html)
            self.assertIn("#register-source",html)
            self.assertNotIn('href="/media/link?',html)
            self.assertIn('<details id="register-source"',html)
            self.assertIn('action="/media/link"',html)
            for path in ("/media","/media/gallery"):
                html=self.get(path).get_data(as_text=True)
                self.assertIn("録音を検索して音源を登録" if lang=="ja" else "Find recordings and register audio sources",html)
            html=self.get("/recordings/detail",query_string=self.ref).get_data(as_text=True)
            self.assertIn('class="media-registration-fields"',html)
            self.assertIn('class="search-grid media-form-grid media-new-track-grid"',html)
            self.assertIn('class="search-grid media-form-grid media-source-grid"',html)
            self.assertIn('class="search-grid media-form-grid media-confirmation-grid"',html)
            self.assertIn('name="locator"',html)
            self.assertNotIn('class="media-track-row"',html)
        self.assertFalse(self.repo.path.exists())
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_linked_track_source_registration_without_duplicate_track(self):
        self.add_link()
        tid=self.repo.list_tracks()[0]["track_id"]
        eid=self.repo.list_editions()[0]["edition_id"]
        destination=f"/media/track/{tid}#add-source"
        before=self.repo.path.read_bytes()
        self.client.set_cookie("jdl_language","ja",domain="127.0.0.1")
        for path,args in (("/recordings/detail",self.ref),
                          (f"/media/edition/{eid}",{})):
            response=self.get(path,query_string=args)
            self.assertEqual(response.status_code,200)
            self.assertIn(destination,response.get_data(as_text=True))
        html=self.get("/recordings/detail",query_string=self.ref).get_data(as_text=True)
        self.assertIn(f'href="/media/track/{tid}"',html)
        from jdl.web.i18n import translate
        self.assertIn(translate("ja","media.already_linked_note"),html)
        # When the only registered track already belongs to this recording,
        # it is not offered again as an unlinked-track selection.
        self.assertNotIn('name="mode" value="existing"',html)
        html=self.get(f"/media/track/{tid}").get_data(as_text=True)
        self.assertIn('id="add-source"',html)
        self.assertIn('class="search-grid media-form-grid media-source-grid"',html)
        self.assertIn('name="action" value="create_media"',html)
        self.assertEqual(self.repo.path.read_bytes(),before)
        response=self.post("/media/action",action="create_media",track_id=str(tid),
                           kind="external_url",locator="https://example.invalid")
        self.assertEqual(response.status_code,303)
        self.assertEqual(len(self.repo.list_tracks()),1)
        self.assertEqual(len(self.repo.list_links()),1)
        self.assertEqual(len(self.repo.list_media()),2)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_assign_unassigned_sources_from_both_sides(self):
        uri = "spotify:track:"+"A"*22
        for kind, locator in (("spotify_uri",uri),("physical","Shelf 2")):
            response=self.post("/media/link",mode="new",title="Same track",kind=kind,
                               locator=locator,confirmation="needs_review",**self.ref)
            self.assertEqual(response.status_code,303,response.get_data(as_text=True))
        a,b=(tr["track_id"] for tr in self.repo.list_tracks())
        eid=self.repo.create_edition("Release A",catalog_number="A-1")
        old=(self.repo.list_media(),self.repo.list_links(),self.repo.list_references())
        before=self.repo.path.read_bytes()
        for lang,label in (("ja","発売盤を割り当てる"),("en","Assign release")):
            self.client.set_cookie("jdl_language",lang,domain="127.0.0.1")
            for path,args in (("/media",{}),("/recordings/detail",self.ref)):
                response=self.get(path,query_string=args)
                self.assertEqual(response.status_code,200,response.get_data(as_text=True))
                html=response.get_data(as_text=True)
                self.assertIn(label,html)
                for tid in (a,b):
                    self.assertRegex(html,rf'href="/media/track/{tid}(\?origin=[^"#]*)?#assign-edition"')
                self.assertIn(uri,html)
                self.assertIn("Shelf 2",html)
            html=self.get(f"/media/track/{a}").get_data(as_text=True)
            self.assertIn('name="action" value="assign_edition"',html)
            self.assertIn('name="action" value="create_edition_and_assign"',html)
            self.assertIn("A-1",html)
            self.assertIn(uri,html)
            html=self.get(f"/media/edition/{eid}").get_data(as_text=True)
            self.assertIn('name="action" value="assign_edition"',html)
            self.assertIn("Shelf 2",html)
        self.assertEqual(self.repo.path.read_bytes(),before)
        response=self.post("/media/action",action="assign_edition",track_id=str(a),edition_id=str(eid))
        self.assertEqual(response.status_code,303,response.get_data(as_text=True))
        self.assertTrue(response.location.endswith(f"/media/edition/{eid}"))
        self.assertIn(uri,self.get(response.location).get_data(as_text=True))
        result=self.post("/media/action",action="create_edition_and_assign",track_id=str(b),
                         title="Release B",artist="Example",catalog_number="B-2",release_year="1960")
        self.assertEqual(result.status_code,303,result.get_data(as_text=True))
        self.assertIn("Release B",self.get(result.location).get_data(as_text=True))
        self.assertEqual((self.repo.list_media(),self.repo.list_links(),self.repo.list_references()),old)
        self.assertEqual(len(self.repo.list_tracks()),2)
        html=self.get("/media").get_data(as_text=True)
        self.assertNotIn('id="assign-edition"',self.get(f"/media/track/{a}").get_data(as_text=True))
        self.assertNotIn("#assign-edition",html)
        for scope in ("recordings","sessions"):
            html=self.get("/media/gallery",query_string={"scope":scope}).get_data(as_text=True)
            self.assertIn("Release A",html)
            self.assertIn("Release B",html)
        for action,data in (("assign_edition",dict(edition_id=str(eid))),
                            ("create_edition_and_assign",dict(title="Orphan"))):
            response=self.post("/media/action",action=action,track_id=str(b),**data)
            self.assertEqual(response.status_code,400)
        self.assertEqual(len(self.repo.list_editions()),2)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_spotify_share_url_registration_forms(self):
        for lang, label in (("ja", "Spotify URI（曲URLも可）"),
                            ("en", "Spotify URI (track URL accepted)")):
            self.client.set_cookie("jdl_language", lang, domain="127.0.0.1")
            html=self.get("/recordings/detail",query_string=self.ref).get_data(as_text=True)
            self.assertIn(label,html)
        a,b,c=("A"*22,"B"*22,"C"*22)
        url=lambda tid: "https://open.spotify.com/intl-ja/track/"+tid+"?si=fixture"
        response=self.post("/media/link",mode="new",title="Synthetic track",
            new_edition="Synthetic edition",kind="spotify_uri",locator=url(a),
            confirmation="confirmed",**self.ref)
        self.assertEqual(response.status_code,303,response.get_data(as_text=True))
        tid=self.repo.list_tracks()[0]["track_id"]
        self.assertEqual(self.repo.list_media()[0]["locator"],"spotify:track:"+a)
        html=self.get(f"/media/track/{tid}").get_data(as_text=True)
        self.assertIn("Spotify URI (track URL accepted)",html)
        response=self.post("/media/action",action="create_media",track_id=str(tid),
                           kind="spotify_uri",locator=url(b))
        self.assertEqual(response.status_code,303)
        response=self.post("/media/action",action="create_media",track_id=str(tid),
                           kind="external_url",locator=url(c))
        self.assertEqual(response.status_code,303)
        self.assertEqual([m["locator"] for m in self.repo.list_media()],
                         ["spotify:track:"+a,"spotify:track:"+b,url(c)])
        mid=self.repo.list_media()[-1]["media_id"]
        response=self.post("/media/action",action="update_media",media_id=str(mid),
                           kind="spotify_uri",locator=url(c))
        self.assertEqual(response.status_code,303)
        self.assertEqual(self.repo.list_media()[-1]["locator"],"spotify:track:"+c)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_csrf_stale_hash_and_no_get_mutation(self):
        response=self.client.post("/media/action",base_url=self.BASE,data={"action":"initialize"})
        self.assertEqual(response.status_code,400)
        self.assertFalse(self.repo.path.exists())
        ref=dict(self.ref,payload_sha256="0"*64)
        response=self.post("/media/link",mode="new",title="x",new_edition="bad",confirmation="confirmed",**ref)
        self.assertEqual(response.status_code,409)
        self.assertFalse(self.repo.path.exists())
        self.assertEqual(self.get("/media/action").status_code,405)

    def test_crud_artwork_backup_and_protected_delete(self):
        response=self.post("/media/action",action="initialize")
        self.assertEqual(response.status_code,303)
        response=self.post("/media/action",action="create_edition",title="Edition",artist="Artist")
        self.assertEqual(response.status_code,303)
        eid=self.repo.list_editions()[0]["edition_id"]
        response=self.post("/media/action",action="create_track",title="Track",edition_id=str(eid))
        self.assertEqual(response.status_code,303)
        tid=self.repo.list_tracks()[0]["track_id"]
        response=self.post("/media/action",action="create_media",track_id=str(tid),kind="external_url",locator="https://example.invalid")
        self.assertEqual(response.status_code,303)
        from PIL import Image
        buf=BytesIO()
        Image.new("RGB",(20,20),"navy").save(buf,format="PNG")
        buf.seek(0)
        response=self.post("/media/action",action="register_artwork",edition_id=str(eid),primary="1",
                           image=(buf,"cover.png"))
        self.assertEqual(response.status_code,303,response.get_data(as_text=True))
        from jdl.media_research import ArtworkRepository
        aid=ArtworkRepository(self.repo).list_artworks()[0]["artwork_id"]
        image=self.get(f"/media/image/{aid}")
        self.assertEqual(image.status_code,200)
        self.assertEqual(image.mimetype,"image/png")
        self.assertEqual(self.get(f"/media/edition/{eid}").status_code,200)
        self.assertEqual(self.get(f"/media/track/{tid}").status_code,200)
        self.assertEqual(self.post("/media/action",action="delete_edition",edition_id=str(eid),confirm="1").status_code,400)
        self.assertEqual(self.post("/media/action",action="create_backup").status_code,303)
        self.assertEqual(len(list((self.repo.path.parent/"backups").glob("media-*.zip"))),1)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)

    def test_sidecar_corruption_does_not_break_recording_detail(self):
        self.repo.path.parent.mkdir(parents=True)
        self.repo.path.write_bytes(b"bad media database")
        response=self.get("/recordings/detail",query_string=self.ref)
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.paths.database_path.read_bytes(),self.original)


if __name__=="__main__":
    unittest.main()
