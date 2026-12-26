"""Create a NEW isolated Stage 12-D visual-check library, never user data."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tests"))

from PIL import Image, ImageDraw
from common_json_fixtures import ReviewFixture
from jdl.paths import resolve_paths, validate_local_path
from jdl.storage import initialize_database, import_document
from jdl.media_research import MediaRepository, ArtworkRepository


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--library-root",type=Path,required=True)
    parser.add_argument("--unassigned",action="store_true",help="Include two same-title unassigned tracks for the Stage 13 assignment check")
    args=parser.parse_args()
    library=args.library_root
    validate_local_path(library)
    # Exclusive new root: cannot seed any preexisting library.
    library.mkdir(mode=0o700,parents=True,exist_ok=False)
    paths=resolve_paths(mode="development",library_root=library)
    initialize_database(paths.database_path)
    fixture=ReviewFixture();fixture.setUp()
    doc=fixture.convert()
    doc["source_snapshots"][0]["media_type"]="text/html"
    source=library/"synthetic-fixture.json"
    source.write_text(json.dumps(doc),encoding="utf-8")
    result=import_document(paths.database_path,source)
    if result.status!="imported_new_source":
        raise RuntimeError(result)
    repo=MediaRepository(paths)
    repo.initialize()
    art=ArtworkRepository(repo)
    source_id=doc["sources"][0]["source_document_id"]
    record_id=doc["recordings"][0]["recording_id"]
    reference=dict(source_document_id=source_id,artifact_id=result.common_json_document_id,
        payload_sha256=result.payload_sha256,recording_id=record_id,evidence="Synthetic visual-check fixture")
    for i,(title,medium,color,accent,state) in enumerate((
        ("Studio Studies - Test edition A","LP","#164553","#e6b77e","confirmed"),
        ("Studio Studies - Test edition B","CD","#513e66","#c6a6f2","needs_review"),
        ("Alternate Test Release","Digital","#2c3544","#bfcf80","confirmed")),1):
        eid=repo.create_edition(title,artist="Synthetic Ensemble",label="Demo Label",
            catalog_number=f"DEMO-{i:03}",medium=medium,release_year=1960+i,
            notes="Synthetic demonstration record; not actual discography.")
        track=repo.create_track(f"Test recording {i}",edition_id=eid,disc_number=1,track_number=1)
        repo.create_media(track,"physical",f"Demo reference {i}")
        repo.link_recording(track,confirmation=state,**reference)
        if i<=2:
            file=library/f"synthetic-cover-{i}.png"
            with Image.new("RGB",(600,600),color) as cover:
                draw=ImageDraw.Draw(cover)
                draw.rectangle((40,40,560,560),outline=accent,width=7)
                draw.ellipse((130,130,470,470),outline=accent,width=20)
                draw.ellipse((260,260,340,340),fill=accent)
                draw.text((65,65),"SYNTHETIC DEMO",fill=accent)
                draw.text((65,510),f"TEST EDITION {i}",fill=accent)
                cover.save(file)
            art.register(file,edition_id=eid,primary=True,source="Synthetic image",rights_note="Generated for local testing")
    if args.unassigned:
        for kind,locator in (("spotify_uri","spotify:track:"+"A"*22),("physical","Demo CD shelf 4")):
            repo.create_linked_track(title="Same title - test track",media=(kind,locator),
                confirmation="needs_review",**reference)
        print("2 unassigned same-title tracks with different synthetic source references.")
    print("Synthetic visual-check library:",library)
    print("Recording ID:",record_id)
    print("Source ID:",source_id)
    print("3 editions, 2 generated test covers, 1 review link. No real source or music files.")


if __name__=="__main__":
    main()
