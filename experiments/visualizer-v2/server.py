"""Local preview, OpenCV calibration and bridge to the EXISTING local analyzer.
No model is imported here. Uploaded images and generated layers stay in memory.
"""
import argparse
import base64
import json
import socket
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ANALYZER = "http://127.0.0.1:8000"


def decode_png(value, color):
    if not isinstance(value, str) or not value.startswith("data:image/png;base64,"):
        raise ValueError("Image PNG attendue")
    payload = base64.b64decode(value.split(",", 1)[1], validate=True)
    # Inspect dimensions before allocating decoded pixels.
    if payload[:8] != b"\x89PNG\r\n\x1a\n" or len(payload) < 24:
        raise ValueError("PNG invalide")
    width = int.from_bytes(payload[16:20], "big")
    height = int.from_bytes(payload[20:24], "big")
    if min(width, height) < 1 or max(width, height) > 4096 or width*height > 8_000_000:
        raise ValueError("Résolution de préparation trop grande")
    image = cv2.imdecode(np.frombuffer(payload, np.uint8), color)
    if image is None:
        raise ValueError("Image indécodable")
    return image


def prepare_import(data):
    photo = decode_png(data["photo"], cv2.IMREAD_COLOR)
    floor = decode_png(data["floorMask"], cv2.IMREAD_GRAYSCALE)
    occ = decode_png(data["occluderMask"], cv2.IMREAD_GRAYSCALE)
    h, w = photo.shape[:2]
    if floor.shape != (h,w) or occ.shape != (h,w):
        raise ValueError("Photo et masques ne sont pas alignés")
    visible = (floor/255.*(1-occ/255.)).astype(np.float32)
    if np.count_nonzero(visible > .5) < max(100, w*h*.005):
        raise ValueError("Le sol visible détecté est trop réduit pour poser le parquet")
    plane = data["plane"]
    points = [[float(p["x"])*w,float(p["y"])*h] for p in plane["quad"]]
    model = homography(points,[plane["meters"]["width"],plane["meters"]["depth"]])
    H = np.array(model["H_floor_to_image"]).reshape(3,3)
    inverse = np.array(model["H_image_to_floor"]).reshape(3,3)
    # Visible reference handles; keep original floor phase separately.
    ys,xs=np.where(visible>.5)
    index=np.argmin((xs/w-.5)**2+(ys/h-.84)**2)
    center=cv2.perspectiveTransform(np.array([[[xs[index],ys[index]]]],np.float64),inverse)[0,0]
    size=np.array([1.2,1.2])
    for _ in range(18):
        origin=center-size/2
        floor_points=origin+np.array([[0,0],[size[0],0],size,[0,size[1]]])
        reference=cv2.perspectiveTransform(floor_points[None],H)[0]
        if np.all(reference>[w*.02,h*.02]) and np.all(reference<[w*.98,h*.98]):
            break
        size*=.8
    if min(size)<=.1:
        raise ValueError("Perspective estimée instable : essayez une photo montrant davantage le sol")
    model=homography(reference.tolist(),size.tolist())
    # Same low-frequency linear-light principle as the frozen benchmark. Work
    # at <=768px for the broad layer; contact remains in source render pixels.
    scale=min(1.,768/max(w,h))
    small=cv2.resize(photo,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    support=cv2.resize(visible,(small.shape[1],small.shape[0]),interpolation=cv2.INTER_AREA)
    rgb=small[:,:,::-1].astype(np.float32)/255
    linear=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    lum=linear@np.array([.2126,.7152,.0722],np.float32)
    sigma=max(small.shape[:2])*.045
    den=cv2.GaussianBlur(support,(0,0),sigma)
    low=cv2.GaussianBlur(lum*support,(0,0),sigma)/np.maximum(den,1e-5)
    samples=low[support>.5]
    gain=np.clip(low/max(float(np.median(samples)),.03),.35,1.8)
    gain[den<.001]=1
    gain=cv2.resize(gain,(w,h),interpolation=cv2.INTER_LINEAR)
    packed=np.rint(gain*16384).astype(np.uint16)
    wide=cv2.GaussianBlur(occ.astype(np.float32)/255,(0,0),5)
    contact=np.clip(wide-occ/255.,0,1)
    layer=np.stack([packed%256,packed//256,np.rint(contact*255)],axis=-1).astype(np.uint8)
    ok,png=cv2.imencode(".png",layer[:,:,::-1])
    if not ok:
        raise ValueError("Préparation de la lumière impossible")
    return dict(width=w,height=h,points=reference.tolist(),meters=size.tolist(),
                floorOffset=origin.tolist(),baseOrientation=float(plane.get("rotationDeg",0)),
                patternOffset=[plane.get("origin",{}).get("u",0),plane.get("origin",{}).get("v",0)],
                lighting="data:image/png;base64,"+base64.b64encode(png).decode("ascii"),**model)


def homography(points, meters):
    image = np.asarray(points, dtype=np.float64)
    width, depth = map(float, meters)
    if image.shape != (4, 2) or not np.isfinite(image).all() or not (0.1 < width < 100 and 0.1 < depth < 100):
        raise ValueError("Quatre points finis et des dimensions positives sont nécessaires")
    contour = image.astype(np.float32)
    if not cv2.isContourConvex(contour) or abs(cv2.contourArea(contour)) < 25:
        raise ValueError("Le quadrilatère doit être convexe, non croisé et non dégénéré")
    floor = np.array([[0, 0], [width, 0], [width, depth], [0, depth]], np.float64)
    forward, _ = cv2.findHomography(floor, image, 0)
    ok, inverse = cv2.invert(forward)
    if not ok:
        raise ValueError("Perspective singulière")
    roundtrip = cv2.perspectiveTransform(cv2.perspectiveTransform(floor[None], forward), inverse)[0]
    error = float(np.max(np.linalg.norm(roundtrip - floor, axis=1)))
    # Reject a projective pole inside the calibrated rectangle.
    denominators = np.c_[floor, np.ones(4)] @ forward[2]
    if np.min(denominators) * np.max(denominators) <= 0 or error > 1e-5:
        raise ValueError("Perspective instable")
    return dict(H_floor_to_image=forward.flatten().tolist(), H_image_to_floor=inverse.flatten().tolist(), roundTripMeters=error)


class Handler(SimpleHTTPRequestHandler):
    def send_json(self,status,value):
        payload=json.dumps(value,ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def do_GET(self):
        if self.path=="/visualizer-v2/analysis-health":
            try:
                with urlopen(ANALYZER+"/health",timeout=3) as response:
                    self.send_json(200,json.load(response))
            except (URLError,TimeoutError,OSError):
                self.send_json(503,{"error":"Le service d’analyse local n’est pas démarré. Relancez tools/visualizer-v2.cmd."})
            return
        super().do_GET()

    def do_POST(self):
        if self.path not in {"/visualizer-v2/homography","/visualizer-v2/analyze","/visualizer-v2/import-prepare"}:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            limit=21*1024*1024 if self.path.endswith("/analyze") else 60*1024*1024 if self.path.endswith("/import-prepare") else 4096
            if not 0 < length <= limit:
                raise ValueError("Requête invalide")
            body=self.rfile.read(length)
            if self.path.endswith("/analyze"):
                content_type=self.headers.get("Content-Type","")
                if not content_type.startswith("multipart/form-data;"):
                    raise ValueError("Photo attendue au format multipart")
                request=Request(ANALYZER+"/v1/analyze-room",data=body,headers={"Content-Type":content_type,"X-Analysis-Profile":"visualizer"},method="POST")
                with urlopen(request,timeout=180) as response:
                    self.send_json(200,json.load(response))
                return
            data = json.loads(body)
            result = prepare_import(data) if self.path.endswith("/import-prepare") else homography(data["points"], data["meters"])
            status = 200
        except HTTPError as error:
            try:
                result=json.loads(error.read())
            except ValueError:
                result={"error":"Le service d’analyse a refusé la photo"}
            status=error.code
        except (URLError,TimeoutError,socket.timeout) as error:
            result,status={"error":"Service d’analyse indisponible ou délai dépassé. Relancez le lanceur puis réessayez."},503
        except (ValueError, KeyError, TypeError, cv2.error) as error:
            result, status = {"error": str(error)}, 400
        self.send_json(status,result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8896)
    args = parser.parse_args()
    print(f"http://127.0.0.1:{args.port}/tools/visualizer-v2.html", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(ROOT))).serve_forever()
