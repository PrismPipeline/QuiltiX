import logging
import threading
from collections import Counter
from pathlib import Path

from qtpy import QtCore, QtGui, QtWidgets
from qtpy.QtCore import Signal  # type: ignore

from QuiltiX.constants import ROOT
from QuiltiX.qx_polyhaven import DownloadCancelled, PolyHaven

logger = logging.getLogger(__name__)


class _WorkerSignals(QtCore.QObject):
    finished = Signal(object, object)
    progress = Signal(str)


class _Worker(QtCore.QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function = function
        self.signals = _WorkerSignals()
        self.cancelled = threading.Event()

    def run(self):
        try:
            result = self.function(self.cancelled.is_set, self.signals.progress.emit)
        except DownloadCancelled:
            self.signals.finished.emit(None, DownloadCancelled())
        except Exception as error:
            logger.exception("Poly Haven background operation failed")
            self.signals.finished.emit(None, error)
        else:
            self.signals.finished.emit(result, None)


class _TextureDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, grid: QtWidgets.QListWidget):
        super().__init__(grid)
        self.grid = grid

    def sizeHint(self, option, index):
        return self.grid.gridSize()

    def paint(self, painter, option, index):
        self.initStyleOption(option, index)
        grid = self.grid
        icon_size = grid.iconSize()
        icon_rect = QtCore.QRect(
            option.rect.x() + (option.rect.width() - icon_size.width()) // 2,
            option.rect.y() + 6,
            icon_size.width(),
            icon_size.height(),
        )
        text_rect = option.rect.adjusted(4, icon_size.height() + 12, -4, -4)
        painter.save()
        grid.style().drawPrimitive(QtWidgets.QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, grid)
        option.icon.paint(painter, icon_rect)
        selected = option.state & QtWidgets.QStyle.StateFlag.State_Selected
        role = QtGui.QPalette.ColorRole.HighlightedText if selected else QtGui.QPalette.ColorRole.Text
        painter.setPen(option.palette.color(role))
        painter.setFont(option.font)
        painter.setClipRect(text_rect)
        painter.drawText(
            text_rect,
            QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.TextFlag.TextWordWrap,
            option.text,
        )
        painter.restore()


class PolyHavenWidget(QtWidgets.QWidget):
    material_ready = Signal(str, str)

    def __init__(self, directory=None, parent=None):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        if directory is None:
            documents = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.DocumentsLocation)
            if not documents:
                raise RuntimeError("The user's Documents directory is not available.")
            directory = Path(documents) / "QuiltiX" / "PolyHaven"
        self.client = PolyHaven(directory)
        self.settings = QtCore.QSettings("QuiltiX", "QuiltiX")
        self.pool = QtCore.QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.workers = set()
        self.active = False
        self._visible = False
        self._closing = False
        self.activation_timer = QtCore.QTimer(self)
        self.activation_timer.setSingleShot(True)
        self.activation_timer.setInterval(100)
        self.activation_timer.timeout.connect(self._activate)
        self.catalog = None
        self.catalog_fresh = False
        self.catalog_worker = None
        self.download_worker = None
        self.thumbnails = {}
        self.thumbnail_pending = set()
        self.thumbnail_workers = {}
        self.thumbnail_failed = set()
        self.category = ""
        self._build_ui()

    def _build_ui(self):
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search textures...")
        self.search_timer = QtCore.QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(200)
        self.search.textChanged.connect(self.search_timer.start)
        self.search_timer.timeout.connect(self._filter)

        self.resolution = QtWidgets.QComboBox()
        for value in ("1k", "2k", "4k", "8k", "16k"):
            self.resolution.addItem(value.upper(), value)
        saved = self.settings.value("polyhaven/resolution", "1k")
        self.resolution.setCurrentIndex(max(0, self.resolution.findData(saved)))
        self.resolution.currentIndexChanged.connect(
            lambda: self.settings.setValue("polyhaven/resolution", self.resolution.currentData())
        )
        icons = Path(ROOT) / "resources" / "icons"
        self.refresh_button = QtWidgets.QToolButton()
        self.refresh_button.setIcon(QtGui.QIcon(str(icons / "update.svg")))
        self.refresh_button.setToolTip("Refresh textures")
        self.refresh_button.setAccessibleName("Refresh textures")
        self.refresh_button.clicked.connect(self.refresh)

        self.categories = QtWidgets.QTreeWidget()
        self.categories.setHeaderLabel("Categories")
        self.categories.currentItemChanged.connect(self._category_changed)

        self.categories_button = QtWidgets.QToolButton()
        self.categories_button.setIcon(QtGui.QIcon(str(icons / "categories.svg")))
        self.categories_button.setToolTip("Show categories")
        self.categories_button.setAccessibleName("Show categories")
        self.categories_button.setCheckable(True)
        self.categories_button.setChecked(True)
        self.categories_button.toggled.connect(self.categories.setVisible)

        self.grid = QtWidgets.QListWidget()
        self.grid.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.grid.setMovement(QtWidgets.QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setItemDelegate(_TextureDelegate(self.grid))
        self.grid.setWordWrap(True)
        self.grid.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._context_menu)
        self.grid.itemDoubleClicked.connect(lambda item: self._download(item, "open"))
        self.grid.verticalScrollBar().valueChanged.connect(self._schedule_thumbnails)
        self.grid.viewport().installEventFilter(self)
        splitter = QtWidgets.QSplitter()
        splitter.addWidget(self.categories)
        splitter.addWidget(self.grid)
        splitter.setStretchFactor(1, 1)

        self.large_thumbnails_button = QtWidgets.QToolButton()
        self.large_thumbnails_button.setIcon(QtGui.QIcon(str(icons / "large-thumbnails.svg")))
        self.large_thumbnails_button.setToolTip("Large thumbnails")
        self.large_thumbnails_button.setAccessibleName("Large thumbnails")
        self.large_thumbnails_button.setCheckable(True)
        self.large_thumbnails_button.toggled.connect(lambda large: self._set_thumbnail_size(128 if large else 64))
        for button in (self.categories_button, self.large_thumbnails_button, self.refresh_button):
            button.setFixedSize(24, 24)
            button.setIconSize(QtCore.QSize(16, 16))
            button.setStyleSheet(
                "QToolButton { qproperty-iconSize: 16px; padding: 3px; }"
                "QToolButton:checked { background-color: #555555; }"
            )
        self._set_thumbnail_size(64)

        self.status = QtWidgets.QLabel("Open this tab to load Poly Haven textures.")
        self.status.setWordWrap(True)
        self.cancel_button = QtWidgets.QPushButton("Cancel download")
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self._cancel_download)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        header = QtWidgets.QHBoxLayout()
        header.addWidget(self.categories_button)
        header.addWidget(self.search, 1)
        header.addWidget(QtWidgets.QLabel("Resolution:"))
        header.addWidget(self.resolution)
        header.addWidget(self.large_thumbnails_button)
        header.addWidget(self.refresh_button)
        footer = QtWidgets.QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.progress)
        footer.addWidget(self.cancel_button)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(splitter, 1)
        layout.addLayout(footer)
        attribution = QtWidgets.QLabel(
            '<a href="https://polyhaven.com/" style="color:#ffffff;">Visit Poly Haven</a>'
        )
        attribution.setOpenExternalLinks(True)
        attribution.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextBrowserInteraction)
        footer.addWidget(attribution)

    def _set_thumbnail_size(self, size):
        self.grid.setIconSize(QtCore.QSize(size, size))
        self.grid.setGridSize(QtCore.QSize(size + 32, size + 16 + 2 * self.grid.fontMetrics().lineSpacing()))
        self.grid.doItemsLayout()
        self._schedule_thumbnails()

    def eventFilter(self, watched, event):
        if watched == self.grid.viewport() and event.type() in (QtCore.QEvent.Type.Resize, QtCore.QEvent.Type.Show):
            self._schedule_thumbnails()
        return super().eventFilter(watched, event)

    def set_active(self, visible):
        self._visible = visible
        if not visible:
            self.active = False
            self.activation_timer.stop()
            if self.catalog_worker:
                self.catalog_worker.cancelled.set()
            for worker in self.thumbnail_workers.values():
                worker.cancelled.set()
            return
        self.activation_timer.start()

    def _activate(self):
        if not self._visible or not self.isVisible():
            return
        self.active = True
        if self.catalog is not None:
            self.catalog_fresh = self.client.catalog_is_fresh()
        if self.catalog is None and self.catalog_worker is None:
            self._start_catalog_cache()
        elif not self.catalog_fresh and self.catalog_worker is None:
            self.refresh()
        self._schedule_thumbnails()

    def _start(self, function, finished, progress=None):
        worker = _Worker(function)
        self.workers.add(worker)

        def done(result, error):
            self.workers.discard(worker)
            if not self._closing:
                finished(result, error)

        worker.signals.finished.connect(done)
        if progress is not None:
            worker.signals.progress.connect(progress)
        self.pool.start(worker)
        return worker

    def _start_catalog_cache(self):
        self.status.setText("Loading Poly Haven catalog...")
        self.catalog_worker = self._start(lambda _cancel, _progress: self.client.cached_catalog(), self._cache_loaded)

    def _cache_loaded(self, result, error):
        self.catalog_worker = None
        if error is not None:
            self.status.setText(f"Could not read the Poly Haven catalog: {error}")
            return
        catalog, self.catalog_fresh = result
        if catalog:
            self._set_catalog(catalog)
        if self.active and not self.catalog_fresh:
            self.refresh()

    def refresh(self):
        if not self.active or self.catalog_worker is not None:
            return
        self.status.setText("Refreshing Poly Haven textures...")
        self.refresh_button.setEnabled(False)
        self.catalog_worker = self._start(
            lambda cancel, _progress: self.client.refresh_catalog(cancel), self._catalog_loaded
        )

    def _catalog_loaded(self, result, error):
        self.catalog_worker = None
        self.refresh_button.setEnabled(True)
        if error is not None:
            if isinstance(error, DownloadCancelled):
                if self.active:
                    self.refresh()
            else:
                self.status.setText(f"Could not refresh Poly Haven: {error}")
            return
        self.catalog_fresh = True
        self._set_catalog(result)

    def _set_catalog(self, catalog):
        previous = self.catalog["assets"] if self.catalog else {}
        for asset_id, asset in catalog["assets"].items():
            if asset_id in previous and self._thumbnail_key(previous[asset_id]) != self._thumbnail_key(asset):
                self.thumbnails.pop(asset_id, None)
                self.thumbnail_failed.discard(asset_id)
        self.catalog = catalog
        self.categories.clear()
        assets = catalog["assets"]
        counts = Counter()
        for asset in assets.values():
            parts = asset.get("category", "").split("/")
            for index in range(1, len(parts) + 1):
                counts["/".join(parts[:index])] += 1
        all_item = QtWidgets.QTreeWidgetItem([f"All ({len(assets)})"])
        all_item.setData(0, QtCore.Qt.ItemDataRole.UserRole, "")
        self.categories.addTopLevelItem(all_item)

        def add_category(parent, category):
            item = QtWidgets.QTreeWidgetItem([f"{category['name']} ({counts[category['path']]})"])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, category["path"])
            parent.addChild(item)
            for child in category.get("children", []):
                add_category(item, child)

        for category in catalog["categories"]:
            add_category(self.categories.invisibleRootItem(), category)
        self.categories.setCurrentItem(all_item)
        self._filter()

    def _category_changed(self, current, _previous):
        self.category = current.data(0, QtCore.Qt.ItemDataRole.UserRole) if current else ""
        self._filter()

    def _matching(self, asset_id, asset):
        category = asset.get("category", "")
        if self.category and category != self.category and not category.startswith(self.category + "/"):
            return False
        tags = set(asset.get("tags", []))
        text = " ".join((asset_id, asset.get("name", ""), *tags)).casefold()
        return all(word in text for word in self.search.text().casefold().split())

    def _filter(self):
        if self.catalog is None:
            return
        assets = self.catalog["assets"]
        matches = [(key, asset) for key, asset in assets.items() if self._matching(key, asset)]
        matches.sort(key=lambda pair: pair[1].get("name", pair[0]).casefold())
        self.grid.clear()
        for asset_id, asset in matches:
            item = QtWidgets.QListWidgetItem(asset.get("name", asset_id))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, asset_id)
            item.setToolTip("\n".join(filter(None, (asset.get("name", asset_id), asset.get("description", "")))))
            if asset_id in self.thumbnails:
                item.setIcon(self.thumbnails[asset_id])
            self.grid.addItem(item)
        self._show_texture_count()
        self._schedule_thumbnails()

    def _show_texture_count(self):
        count = self.grid.count()
        self.status.setText(f"{count} textures" if count else "No textures match these filters.")

    def _schedule_thumbnails(self, *_args):
        if self.active:
            QtCore.QTimer.singleShot(0, self._load_visible_thumbnails)

    def _load_visible_thumbnails(self):
        if not self.active or not self.catalog or not self.grid.isVisible():
            return
        viewport = self.grid.viewport().rect()
        for index in range(self.grid.count()):
            if len(self.thumbnail_pending) >= 4:
                break
            item = self.grid.item(index)
            asset_id = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if (
                asset_id in self.thumbnails
                or asset_id in self.thumbnail_pending
                or asset_id in self.thumbnail_failed
                or not self.grid.visualItemRect(item).intersects(viewport)
            ):
                continue
            self.thumbnail_pending.add(asset_id)
            asset = self.catalog["assets"][asset_id]
            thumbnail_key = self._thumbnail_key(asset)
            self.thumbnail_workers[asset_id] = self._start(
                lambda cancel, _progress, key=asset_id, data=asset: self.client.thumbnail(key, data, cancel),
                lambda result, error, key=asset_id, version=thumbnail_key: self._thumbnail_loaded(
                    key, version, result, error
                ),
            )

    @staticmethod
    def _thumbnail_key(asset):
        return asset.get("img_version"), asset.get("thumbnail_url")

    def _thumbnail_loaded(self, asset_id, thumbnail_key, data, error):
        self.thumbnail_pending.discard(asset_id)
        self.thumbnail_workers.pop(asset_id, None)
        if not self.catalog or asset_id not in self.catalog["assets"]:
            return
        if thumbnail_key != self._thumbnail_key(self.catalog["assets"][asset_id]):
            self._schedule_thumbnails()
            return
        if error is not None:
            if not isinstance(error, DownloadCancelled):
                self.thumbnail_failed.add(asset_id)
                self.status.setText(f"Could not load thumbnail for {asset_id}: {error}")
        else:
            image = QtGui.QImage.fromData(data)
            if image.isNull():
                self.thumbnail_failed.add(asset_id)
                self.status.setText(f"Could not decode thumbnail for {asset_id}.")
            else:
                icon = QtGui.QIcon(QtGui.QPixmap.fromImage(image))
                self.thumbnails[asset_id] = icon
                for index in range(self.grid.count()):
                    item = self.grid.item(index)
                    if item.data(QtCore.Qt.ItemDataRole.UserRole) == asset_id:
                        item.setIcon(icon)
                        break
        self._schedule_thumbnails()

    def _context_menu(self, position):
        item = self.grid.itemAt(position)
        if item is None:
            return
        menu = QtWidgets.QMenu(self)
        open_action = menu.addAction("Open material")
        add_action = menu.addAction("Add to graph")
        selected = menu.exec_(self.grid.viewport().mapToGlobal(position))
        if selected == open_action:
            self._download(item, "open")
        elif selected == add_action:
            self._download(item, "add")

    def _download(self, item, action):
        if self.download_worker is not None:
            self.status.setText("Another Poly Haven download is already running.")
            return
        if self.catalog is None:
            self.status.setText("The Poly Haven catalog is not available.")
            return
        asset_id = item.data(QtCore.Qt.ItemDataRole.UserRole)
        requested = self.resolution.currentData()
        files_hash = self.catalog["assets"][asset_id].get("files_hash", "")
        self.cancel_button.show()
        self.progress.show()
        self.download_worker = self._start(
            lambda cancel, report: self.client.download(asset_id, requested, cancel, report, files_hash),
            lambda result, error: self._download_finished(result, error, action, requested),
            self.status.setText,
        )

    def _cancel_download(self):
        if self.download_worker:
            self.download_worker.cancelled.set()
            self.status.setText("Cancelling download...")

    def _download_finished(self, result, error, action, requested):
        self.download_worker = None
        self.progress.hide()
        self.cancel_button.hide()
        if isinstance(error, DownloadCancelled):
            self.status.setText("Download cancelled.")
        elif error is not None:
            self.status.setText(f"Could not download material: {error}")
            QtWidgets.QMessageBox.critical(self, "Poly Haven", f"Could not download material:\n{error}")
        else:
            path, resolution = result
            if resolution != requested:
                logger.info("Downloaded Poly Haven material at %s instead of requested %s", resolution, requested)
            self._show_texture_count()
            self.material_ready.emit(str(path), action)

    def shutdown(self):
        self.active = False
        self._visible = False
        self._closing = True
        self.activation_timer.stop()
        for worker in self.workers:
            worker.cancelled.set()
        self.pool.waitForDone()
