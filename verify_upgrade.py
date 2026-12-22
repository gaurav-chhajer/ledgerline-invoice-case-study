import tempfile,json
from pathlib import Path
import app
with tempfile.TemporaryDirectory() as d:
    app.DB=Path(d)/"test.sqlite"
    c=app.app.test_client()
    def run(name):
        return json.loads(c.post("/api/run",data={"sample":name}).data.decode().splitlines()[-1])["run"]
    r=run("unfamiliar.pdf")
    assert r["status"]=="Review" and r["comparison"] and len(r["extraction_evidence"])==8, r
    assert c.post(f"/api/runs/{r['id']}/review",json={"action":"verify","note":"Compared invoice source"}).json["status"]=="Approved"
    assert run("unfamiliar.pdf")["status"]=="Rejected"
    assert c.post(f"/api/runs/{r['id']}/review",json={"action":"reject","note":"Too late"}).status_code==409
    r=run("variance.pdf")
    assert c.post(f"/api/runs/{r['id']}/review",json={"action":"verify","note":"Invalid override"}).status_code==409
    assert c.post(f"/api/runs/{r['id']}/review",json={"action":"correction","note":"Ask for corrected total"}).json["reviews"][0]["action"]=="correction"
    assert c.post(f"/api/runs/{r['id']}/review",json={"action":"reject","note":"Incorrect total"}).json["status"]=="Rejected"
    other=app.app.test_client()
    assert other.get("/api/runs").json==[]
    assert c.post("/api/workspace/reset").status_code==200
    assert c.get("/api/runs").json==[]
    assert run("unfamiliar.pdf")["status"]=="Review"
    print("ML extraction, reviewer verification, blocked overrides, rejection, correction, isolation and reset passed")
