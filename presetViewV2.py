import sys, os, hashlib, shutil
import numpy as np
import cv2
from lxml import etree

from PySide6.QtWidgets import (
    QApplication, QWidget, QPushButton, QLabel, QFileDialog,
    QListWidget, QListWidgetItem, QVBoxLayout, QHBoxLayout,
    QTreeView, QFileSystemModel, QSplitter, QMessageBox
)
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtCore import Qt, QSize, QThread, Signal

CACHE_DIR = "_preset_cache"
THUMB_SIZE = 220


# ---------- XMP PARSE ----------

def parse_xmp(path):
    p = {}
    try:
        tree = etree.parse(path)
        root = tree.getroot()
        txt = etree.tostring(root).decode().lower()

        def get(tag):
            if tag in txt:
                i = txt.find(tag)
                s = txt[i:i+80]
                num = "".join(c for c in s if c in "-.0123456789")
                try:
                    return float(num)
                except:
                    return 0
            return 0

        p["exposure"] = get("crs:exposure")
        p["contrast"] = get("crs:contrast")
        p["sat"] = get("crs:saturation")
        p["temp"] = get("crs:temperature")
        p["tint"] = get("crs:tint")
        p["high"] = get("crs:highlight")
        p["shadow"] = get("crs:shadow")

    except:
        pass
    return p


# ---------- IMAGE APPLY ----------

def apply_basic(img, p):
    out = img.astype("float32").copy()

    if "exposure" in p:
        out *= (1 + p["exposure"] * 0.4)

    if "contrast" in p:
        a = 1 + p["contrast"] / 120
        out = (out - 127) * a + 127

    if "sat" in p:
        hsv = cv2.cvtColor(out.clip(0,255).astype("uint8"), cv2.COLOR_BGR2HSV).astype("float32")
        hsv[:,:,1] *= (1 + p["sat"]/120)
        out = cv2.cvtColor(hsv.clip(0,255).astype("uint8"), cv2.COLOR_HSV2BGR).astype("float32")

    if "temp" in p:
        out[:,:,2] += p["temp"] * 0.6
        out[:,:,0] -= p["temp"] * 0.4

    if "tint" in p:
        out[:,:,1] += p["tint"] * 0.5

    if "high" in p:
        out += p["high"] * 0.3

    if "shadow" in p:
        out -= p["shadow"] * 0.2

    return out.clip(0,255).astype("uint8")


# ---------- WORKER ----------

class ThumbWorker(QThread):
    ready = Signal(str, QPixmap)

    def __init__(self, img_small, preset):
        super().__init__()
        self.img_small = img_small
        self.preset = preset

    def run(self):
        p = parse_xmp(self.preset)
        out = apply_basic(self.img_small, p)

        h = hashlib.md5(self.preset.encode()).hexdigest()
        path = os.path.join(CACHE_DIR, h + ".jpg")
        cv2.imwrite(path, out)

        rgb = cv2.cvtColor(out, cv2.COLOR_BGR2RGB)
        hgt, wid, ch = rgb.shape
        pix = QPixmap.fromImage(
            QPixmap.fromImage(
                QPixmap.fromImage
            )
        )

        img = QPixmap(path).scaled(
            THUMB_SIZE, THUMB_SIZE,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation
        )

        self.ready.emit(self.preset, img)


# ---------- MAIN UI ----------

class App(QWidget):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Preset Browser V3")
        self.resize(1400, 800)

        os.makedirs(CACHE_DIR, exist_ok=True)

        self.sample_img = None
        self.img_small = None
        self.workers = []

        self.build_ui()


    def build_ui(self):

        # folder tree
        self.model = QFileSystemModel()
        self.model.setRootPath("")
        self.model.setNameFilters(["*.xmp"])
        self.model.setNameFilterDisables(False)

        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.clicked.connect(self.tree_clicked)

        # list
        self.list = QListWidget()
        self.list.setIconSize(QSize(THUMB_SIZE, THUMB_SIZE))
        self.list.itemClicked.connect(self.preview_full)

        # preview
        self.preview = QLabel("Select sample image")
        self.preview.setAlignment(Qt.AlignCenter)

        # buttons
        btn_img = QPushButton("Select Sample Image")
        btn_img.clicked.connect(self.pick_image)

        btn_clear = QPushButton("Clear Cache")
        btn_clear.clicked.connect(self.clear_cache)

        # layout
        left = QVBoxLayout()
        left.addWidget(btn_img)
        left.addWidget(btn_clear)
        left.addWidget(self.tree)

        mid = QVBoxLayout()
        mid.addWidget(self.list)

        right = QVBoxLayout()
        right.addWidget(self.preview)

        w1 = QWidget(); w1.setLayout(left)
        w2 = QWidget(); w2.setLayout(mid)
        w3 = QWidget(); w3.setLayout(right)

        split = QSplitter()
        split.addWidget(w1)
        split.addWidget(w2)
        split.addWidget(w3)
        split.setSizes([350,450,600])

        main = QVBoxLayout(self)
        main.addWidget(split)


    # ---------- folder tree click ----------

    def tree_clicked(self, index):
        path = self.model.filePath(index)

        if os.path.isdir(path):
            self.load_presets(path)


    def load_presets(self, folder):
        self.list.clear()
        self.workers.clear()

        if self.img_small is None:
            return

        presets = [
            os.path.join(folder,f)
            for f in os.listdir(folder)
            if f.lower().endswith(".xmp")
        ]

        for p in presets:
            item = QListWidgetItem(os.path.basename(p))
            item.setData(Qt.UserRole, p)
            self.list.addItem(item)

            h = hashlib.md5(p.encode()).hexdigest()
            cache = os.path.join(CACHE_DIR, h + ".jpg")

            if os.path.exists(cache):
                item.setIcon(QIcon(cache))
            else:
                w = ThumbWorker(self.img_small, p)
                w.ready.connect(self.thumb_ready)
                self.workers.append(w)
                w.start()


    def thumb_ready(self, preset, pix):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == preset:
                h = hashlib.md5(preset.encode()).hexdigest()
                it.setIcon(QIcon(os.path.join(CACHE_DIR, h + ".jpg")))
                break


    # ---------- image select ----------

    def pick_image(self):
        f,_ = QFileDialog.getOpenFileName(self,"Image","","Images (*.jpg *.png)")
        if not f: return

        self.sample_img = cv2.imread(f)
        self.img_small = cv2.resize(self.sample_img,(600,600))

        self.preview.setPixmap(QPixmap(f).scaled(
            600,600,Qt.KeepAspectRatio,Qt.SmoothTransformation))


    # ---------- preview full ----------

    def preview_full(self,item):
        if self.sample_img is None:
            return

        p = parse_xmp(item.data(Qt.UserRole))
        out = apply_basic(self.sample_img, p)

        tmp = "_full.jpg"
        cv2.imwrite(tmp, out)
        self.preview.setPixmap(QPixmap(tmp).scaled(
            600,600,Qt.KeepAspectRatio,Qt.SmoothTransformation))


    # ---------- cache ----------

    def clear_cache(self):
        shutil.rmtree(CACHE_DIR, ignore_errors=True)
        os.makedirs(CACHE_DIR, exist_ok=True)
        QMessageBox.information(self,"Done","Cache Cleared")


# ---------- run ----------

app = QApplication(sys.argv)
w = App()
w.show()
sys.exit(app.exec())
