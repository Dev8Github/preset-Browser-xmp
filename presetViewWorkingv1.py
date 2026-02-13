import sys
import os
import cv2
import hashlib
import shutil
import xml.etree.ElementTree as ET

from PyQt6.QtWidgets import (
    QApplication, QWidget, QPushButton, QFileDialog, QLabel,
    QListWidget, QListWidgetItem, QVBoxLayout, QHBoxLayout,
    QSplitter, QMessageBox
)
from PyQt6.QtGui import QPixmap, QImage, QIcon
from PyQt6.QtCore import Qt, QSize, QThreadPool, QRunnable, pyqtSignal, QObject


THUMB_SIZE = 260
CACHE_DIR = ".thumb_cache"
MAX_WORKERS = 8


# ---------------- XMP PARSER (Lightroom style) ----------------

def parse_xmp(path):
    data = {}

    try:
        tree = ET.parse(path)
        root = tree.getroot()

        for elem in root.iter():
            for k, v in elem.attrib.items():

                key = k.lower()

                try:
                    val = float(v.replace("+",""))
                except:
                    continue

                if "exposure" in key:
                    data["exposure"] = val

                elif "contrast" in key:
                    data["contrast"] = val

                elif "vibrance" in key:
                    data["sat"] = val * 0.8

                elif "saturation" in key:
                    data["sat"] = val

                elif "temperature" in key:
                    data["temp"] = val

                elif "incrementaltemperature" in key:
                    data["temp"] = val

                elif "tint" in key:
                    data["tint"] = val

                elif "incrementaltint" in key:
                    data["tint"] = val

                elif "highlights" in key:
                    data["high"] = val

                elif "shadows" in key:
                    data["shadow"] = val

    except Exception as e:
        print("Parse error:", path, e)

    return data


# ---------------- IMAGE APPLY ----------------

def apply_basic(img, p):

    # always work in float32
    out = img.astype("float32").copy()

    if "exposure" in p:
        out = out * (1 + p["exposure"] * 0.4)

    if "contrast" in p:
        a = 1 + p["contrast"] / 120
        out = (out - 127.0) * a + 127.0

    if "sat" in p:
        hsv = cv2.cvtColor(out.clip(0,255).astype("uint8"), cv2.COLOR_BGR2HSV).astype("float32")
        hsv[:,:,1] = hsv[:,:,1] * (1 + p["sat"]/120)
        out = cv2.cvtColor(hsv.clip(0,255).astype("uint8"), cv2.COLOR_HSV2BGR).astype("float32")

    if "temp" in p:
        r = out[:,:,2] + (p["temp"] * 0.6)
        b = out[:,:,0] - (p["temp"] * 0.4)
        out[:,:,2] = r
        out[:,:,0] = b

    if "tint" in p:
        out[:,:,1] = out[:,:,1] + (p["tint"] * 0.5)

    if "high" in p:
        out = out + (p["high"] * 0.3)

    if "shadow" in p:
        out = out - (p["shadow"] * 0.2)

    return out.clip(0,255).astype("uint8")


# ---------------- CACHE ----------------

def cache_path(img_path, preset_path):
    os.makedirs(CACHE_DIR, exist_ok=True)
    h = hashlib.md5((img_path + preset_path).encode()).hexdigest()
    return os.path.join(CACHE_DIR, h + ".jpg")


def clear_cache():
    if os.path.exists(CACHE_DIR):
        shutil.rmtree(CACHE_DIR)
        os.makedirs(CACHE_DIR, exist_ok=True)


# ---------------- WORKER ----------------

class ThumbSignal(QObject):
    done = pyqtSignal(str, str)


class ThumbJob(QRunnable):
    def __init__(self, img_small, img_path, preset_path, signal):
        super().__init__()
        self.img_small = img_small
        self.img_path = img_path
        self.preset_path = preset_path
        self.signal = signal

    def run(self):
        cpath = cache_path(self.img_path, self.preset_path)

        if not os.path.exists(cpath):
            preset = parse_xmp(self.preset_path)
            out = apply_basic(self.img_small, preset)
            cv2.imwrite(cpath, out)

        self.signal.done.emit(self.preset_path, cpath)


# ---------------- UI ----------------

class App(QWidget):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("Preset Live Preview Browser V2")
        self.resize(1250, 720)

        self.presets = []
        self.img_path = None
        self.img_full = None
        self.img_small = None

        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(MAX_WORKERS)

        self.signal = ThumbSignal()
        self.signal.done.connect(self.on_thumb_ready)

        self.build_ui()

    # ---------- UI ----------

    def build_ui(self):

        self.btn_preset = QPushButton("Select Preset Folder")
        self.btn_image = QPushButton("Select Sample Image")
        self.btn_cache = QPushButton("Clear Cache")

        self.btn_preset.clicked.connect(self.pick_preset_folder)
        self.btn_image.clicked.connect(self.pick_image)
        self.btn_cache.clicked.connect(self.clear_cache_clicked)

        top = QHBoxLayout()
        top.addWidget(self.btn_preset)
        top.addWidget(self.btn_image)
        top.addWidget(self.btn_cache)

        self.list = QListWidget()
        self.list.setIconSize(QSize(THUMB_SIZE, THUMB_SIZE))
        self.list.itemClicked.connect(self.show_large)

        self.preview = QLabel("Large Preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(self.preview)
        split.setSizes([520, 720])

        layout = QVBoxLayout()
        layout.addLayout(top)
        layout.addWidget(split)

        self.setLayout(layout)

    # ---------- ACTIONS ----------

    def clear_cache_clicked(self):
        clear_cache()
        QMessageBox.information(self, "Cache", "Thumbnail cache cleared")

    def pick_preset_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Preset Folder")
        if not folder:
            return

        self.presets = []
        for root, _, files in os.walk(folder):
            for f in files:
                if f.lower().endswith(".xmp"):
                    self.presets.append(os.path.join(root, f))

        QMessageBox.information(self, "Loaded", f"{len(self.presets)} presets found")
        self.start_render()

    def pick_image(self):
        file, _ = QFileDialog.getOpenFileName(
            self, "Image", "", "Images (*.jpg *.jpeg *.png)"
        )
        if not file:
            return

        self.img_path = file
        self.img_full = cv2.imread(file)

        h, w = self.img_full.shape[:2]
        s = THUMB_SIZE / max(h, w)
        self.img_small = cv2.resize(self.img_full, (int(w*s), int(h*s)))

        self.start_render()

    # ---------- RENDER ----------

    def start_render(self):
        if not self.presets or self.img_small is None:
            return

        self.list.clear()

        for p in self.presets:
            item = QListWidgetItem(os.path.basename(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.list.addItem(item)

            job = ThumbJob(self.img_small, self.img_path, p, self.signal)
            self.pool.start(job)

    def on_thumb_ready(self, preset_path, thumb_path):

        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == preset_path:

                pix = QPixmap(thumb_path).scaled(
                    THUMB_SIZE,
                    THUMB_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )

                item.setIcon(QIcon(pix))
                break

    # ---------- LARGE PREVIEW ----------

    def show_large(self, item):
        ppath = item.data(Qt.ItemDataRole.UserRole)

        preset = parse_xmp(ppath)
        out = apply_basic(self.img_full, preset)

        rgb = cv2.cvtColor(out, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape

        qimg = QImage(rgb.data, w, h, ch*w, QImage.Format.Format_RGB888)

        pix = QPixmap.fromImage(qimg).scaled(
            self.preview.width(),
            self.preview.height(),
            Qt.AspectRatioMode.KeepAspectRatio
        )

        self.preview.setPixmap(pix)

        if QMessageBox.question(self, "Save?", "Save rendered image?") == QMessageBox.StandardButton.Yes:
            path, _ = QFileDialog.getSaveFileName(self, "Save", "", "JPG (*.jpg)")
            if path:
                cv2.imwrite(path, out)


# ---------------- MAIN ----------------

if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = App()
    w.show()
    sys.exit(app.exec())
