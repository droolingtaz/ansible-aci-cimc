"""Mock CIMC XML API (x3) + APIC REST (x3) sharing simulated hardware state.
CIMC i on port 18000+i, APIC i on 19000+i. Time-compressed.
Env: HUU_RESULT=ok|fail, SHUTDOWN=ok|hang, START_VER, APIC_BOOT (s),
     DOWN_NODE=i, BAD_PEER=i (APIC i rejects logins),
     SAME_FP=1 (old and new HUU results look identical),
     IDLE_STATUS=<text> (HUU has never run: overallStatus is <text>),
     VMEDIA=1 (CIMCs have a vMedia mapping),
     COMPONENT_FAIL=<name> (that component fails, overall status still succeeds),
     STUCK_VERSION=1 (HUU succeeds but the CIMC version never changes, and
                      firmware queries take 3 s each after the run)."""
import json, os, socket, threading, time, xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HUU_RESULT = os.environ.get("HUU_RESULT", "ok")
SHUTDOWN = os.environ.get("SHUTDOWN", "ok")
START_VER = os.environ.get("START_VER", "4.1(2f)")
TARGET = "4.2(3e)"
APIC_BOOT = float(os.environ.get("APIC_BOOT", "4"))
BAD_PEER = int(os.environ.get("BAD_PEER", "0"))
SAME_FP = os.environ.get("SAME_FP") == "1"
IDLE_STATUS = os.environ.get("IDLE_STATUS")
VMEDIA = os.environ.get("VMEDIA") == "1"
COMPONENT_FAIL = os.environ.get("COMPONENT_FAIL", "")
STUCK_VERSION = os.environ.get("STUCK_VERSION") == "1"
OLD_START, OLD_END = "2024-01-01 10:00", "2024-01-01 10:40"
LOG = []

class Node:
    def __init__(s, i):
        s.i = i; s.power = "on"; s.booted = time.time() - 1000
        s.ver = START_VER; s.bios = "C220M5.4.1.2c"
        s.huu = None  # trigger time
        s.huu_attrs = ({"overallStatus": IDLE_STATUS} if IDLE_STATUS is not None else
                       {"overallStatus": "Update Completed Successfully",
                        "updateStartTime": OLD_START, "updateEndTime": OLD_END})
        s.shutdown_at = None
    def tick(s):
        now = time.time()
        if s.shutdown_at and now >= s.shutdown_at:
            s.power = "off"; s.shutdown_at = None
        if s.huu:
            t = now - s.huu
            if t < 2:   s.huu_attrs["overallStatus"] = "Update started"; s.power = "on"
            elif t < 12: s.huu_attrs["overallStatus"] = "In Progress"
            elif s.huu_attrs.get("updateEndTime") == "":
                if HUU_RESULT == "ok":
                    s.huu_attrs["overallStatus"] = "Update Completed Successfully"
                    if not STUCK_VERSION:
                        s.ver = TARGET; s.bios = "C220M5.4.2.3c"
                else:
                    s.huu_attrs["overallStatus"] = "Update failed: storage controller"
                s.huu_attrs["updateEndTime"] = OLD_END if SAME_FP else "now"
                s.booted = now; s.power = "on"
    def cimc_down(s):
        return s.huu and 5 <= time.time() - s.huu < 9
    def apic_up(s):
        return s.power == "on" and time.time() - s.booted > APIC_BOOT and not (s.huu and s.huu_attrs.get("updateEndTime") == "")

NODES = {i: Node(i) for i in (1, 2, 3)}
if os.environ.get("DOWN_NODE"): NODES[int(os.environ["DOWN_NODE"])].power = "off"

def objs(n, cls):
    a = []
    if cls == "computeRackUnit":
        a.append(f'<computeRackUnit dn="sys/rack-unit-1" model="APIC-SERVER-M3" serial="WZP{n.i}" name="apic{n.i}" adminPower="policy" operPower="{n.power}"/>')
    elif cls == "firmwareRunning":
        a.append(f'<firmwareRunning dn="sys/rack-unit-1/mgmt/fw-system" deployment="system" type="blade-controller" version="{n.ver}"/>')
        a.append(f'<firmwareRunning dn="sys/rack-unit-1/bios/fw-boot-loader" deployment="boot-loader" type="blade-bios" version="{n.bios}"/>')
    elif cls == "faultInst":
        a.append('<faultInst dn="sys/rack-unit-1/fault-F0001" severity="minor" descr="PSU2 redundancy lost"/>')
    elif cls == "huuFirmwareUpdateStatus":
        at = " ".join(f'{k}="{v}"' for k, v in n.huu_attrs.items())
        a.append(f'<huuFirmwareUpdateStatus dn="sys/huu/firmwareUpdater/updateStatus" currentTime="{time.time()}" {at}/>')
    elif cls == "huuUpdateComponentStatus":
        if n.huu:
            for c in ("CIMC", "BIOS", "MLOM"):
                st = n.huu_attrs["overallStatus"]
                if c == COMPONENT_FAIL and n.huu_attrs.get("updateEndTime"):
                    st = "Update failed"
                a.append(f'<huuUpdateComponentStatus dn="sys/huu/firmwareUpdater/updateStatus/{c}" component="{c}" updateStatus="{st}"/>')
    elif cls == "commVMediaMap":
        if VMEDIA:
            a.append('<commVMediaMap dn="sys/svc-ext/vmedia-svc/vmmap-old-iso" volumeName="old-iso" map="www" remoteShare="http://10.0.30.5/isos/" remoteFile="old.iso" mappingStatus="OK"/>')
    return "".join(a)

class CIMC(BaseHTTPRequestHandler):
    node = None
    def log_message(self, *a): pass
    def do_POST(self):
        n = self.node; n.tick()
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if n.cimc_down():
            self.connection.shutdown(socket.SHUT_RDWR); return
        x = ET.fromstring(body); tag = x.tag
        if tag == "aaaLogin":
            out = '<aaaLogin cookie="" response="yes" outCookie="ck" outRefreshPeriod="600"/>'
        elif tag == "aaaLogout":
            out = '<aaaLogout cookie="" response="yes" outStatus="success"/>'
        elif tag == "configResolveClass":
            c = x.get("classId")
            if STUCK_VERSION and c == "firmwareRunning" and n.huu and n.huu_attrs.get("updateEndTime"):
                time.sleep(3)
            out = f'<configResolveClass cookie="ck" response="yes" classId="{c}"><outConfigs>{objs(n, c)}</outConfigs></configResolveClass>'
        elif tag == "configConfMo":
            mo = list(x.find("inConfig"))[0]
            LOG.append((n.i, mo.tag, dict(mo.attrib)))
            if mo.tag == "computeRackUnit":
                ap = mo.get("adminPower")
                if ap == "soft-shut-down" and SHUTDOWN == "ok": n.shutdown_at = time.time() + 3
                elif ap == "down": n.power = "off"
                elif ap == "up": n.power = "on"; n.booted = time.time()
            elif mo.tag == "huuFirmwareUpdater":
                if not mo.get("remoteIp"):
                    out = '<configConfMo cookie="ck" response="yes" errorCode="ERR-xml" invocationResult="unidentified-fail" errorDescr="remoteIp missing"/>'
                    return self.send(out)
                n.huu = time.time(); n.huu_attrs = {"overallStatus": "Update started",
                              "updateStartTime": OLD_START if SAME_FP else str(time.time()), "updateEndTime": ""}
            out = f'<configConfMo dn="{mo.get("dn")}" cookie="ck" response="yes"><outConfig><{mo.tag} dn="{mo.get("dn")}" status="modified"/></outConfig></configConfMo>'
        else:
            out = '<error errorCode="ERR-xml-parse-error" errorDescr="bad" response="yes"/>'
        self.send(out)
    def send(self, out):
        b = out.encode(); self.send_response(200)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

class APIC(BaseHTTPRequestHandler):
    node = None
    def log_message(self, *a): pass
    def _down(self):
        for n in NODES.values(): n.tick()
        if not self.node.apic_up():
            self.connection.shutdown(socket.SHUT_RDWR); return True
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self._down(): return
        if self.node.i == BAD_PEER:
            return self.reply({"totalCount": "1", "imdata": [{"error": {"attributes": {
                "code": "401", "text": "Username or password is incorrect"}}}]}, code=401)
        self.reply({"imdata": [{"aaaLogin": {"attributes": {"token": "t"}}}]}, cookie=True)
    def do_GET(self):
        if self._down(): return
        LOG.append(("apic-q", self.node.i))
        im = []
        for v in NODES.values():
            if not v.apic_up(): continue
            for m in NODES.values():
                im.append({"infraWiNode": {"attributes": {
                    "dn": f"topology/pod-1/node-{v.i}/av/node-{m.i}", "id": str(m.i), "nodeName": f"apic{m.i}",
                    "health": "fully-fit" if m.apic_up() else "unavailable", "operSt": "available" if m.apic_up() else "unavailable"}}})
        self.reply({"totalCount": str(len(im)), "imdata": im})
    def reply(self, d, cookie=False, code=200):
        b = json.dumps(d).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if cookie: self.send_header("Set-Cookie", "APIC-cookie=t; path=/")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

for i, n in NODES.items():
    for base, cls in ((18000, CIMC), (19000, APIC)):
        h = type(f"{cls.__name__}{i}", (cls,), {"node": n})
        addr = ("127.0.0.1", base + i) if base == 18000 else ("127.0.0.%d" % i, 19000)
        srv = ThreadingHTTPServer(addr, h)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
print("mock up", flush=True)
try:
    while True:
        time.sleep(1)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock_log.json"), "w") as f: json.dump(LOG, f)
except KeyboardInterrupt:
    pass
