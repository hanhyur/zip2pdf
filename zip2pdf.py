#!/usr/bin/env python3
"""ZIP → PDF converter with tkinter GUI.

Extracts a ZIP containing HTML files and renders them to PDF using
headless Chromium (Playwright). Supports single-file or merge-all modes.

Setup:
    pip install playwright pypdf
    playwright install chromium
"""

from __future__ import annotations

import queue
import shutil
import tempfile
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

try:
    from pypdf import PdfWriter
except ImportError:
    PdfWriter = None


PAGE_FORMAT = "A4"
PAGE_MARGIN = {"top": "1cm", "bottom": "1cm", "left": "1cm", "right": "1cm"}
NAV_TIMEOUT_MS = 60_000


def find_html_files(root: Path) -> list[Path]:
    seen: set[Path] = set()
    files: list[Path] = []
    for pattern in ("*.html", "*.htm"):
        for p in root.rglob(pattern):
            if p.is_file() and p not in seen:
                seen.add(p)
                files.append(p)
    files.sort(key=lambda p: (p.name.lower() != "index.html", str(p).lower()))
    return files


def extract_zip(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)


def render_html_to_pdf(page, html_path: Path, out_pdf: Path) -> None:
    url = html_path.resolve().as_uri()
    try:
        page.goto(url, wait_until="networkidle", timeout=NAV_TIMEOUT_MS)
    except Exception:
        page.goto(url, wait_until="load", timeout=NAV_TIMEOUT_MS)
    page.pdf(
        path=str(out_pdf),
        format=PAGE_FORMAT,
        print_background=True,
        margin=PAGE_MARGIN,
    )


def merge_pdfs(pdfs: list[Path], out: Path) -> None:
    writer = PdfWriter()
    try:
        for pdf in pdfs:
            writer.append(str(pdf))
        with open(out, "wb") as f:
            writer.write(f)
    finally:
        writer.close()


class ConvertJob:
    def __init__(
        self,
        zip_path: Path,
        mode: str,
        out_pdf: Path,
        single_html: str | None,
        subfolder: str,
        log_q: "queue.Queue[str]",
        progress_q: "queue.Queue[tuple[int, int]]",
        done_q: "queue.Queue[tuple[str, str]]",
    ):
        self.zip_path = zip_path
        self.mode = mode
        self.out_pdf = out_pdf
        self.single_html = single_html
        self.subfolder = subfolder.strip("/").strip()
        self.log_q = log_q
        self.progress_q = progress_q
        self.done_q = done_q
        self.cancelled = False

    def log(self, msg: str) -> None:
        self.log_q.put(msg)

    def progress(self, current: int, total: int) -> None:
        self.progress_q.put((current, total))

    def run(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="zip2pdf_"))
        try:
            self.log(f"Extracting {self.zip_path.name} …")
            extract_zip(self.zip_path, tmp)

            if self.mode == "single":
                if not self.single_html:
                    raise ValueError("No HTML file selected")
                target = tmp / self.single_html
                if not target.exists():
                    raise FileNotFoundError(f"HTML not found in ZIP: {self.single_html}")
                files = [target]
            else:
                scope = tmp / self.subfolder if self.subfolder else tmp
                if not scope.exists():
                    raise FileNotFoundError(f"Subfolder not in ZIP: {self.subfolder}")
                files = find_html_files(scope)

            if not files:
                raise FileNotFoundError("No HTML files found")

            self.log(f"Converting {len(files)} HTML file(s) …")
            self.progress(0, len(files))

            pdf_dir = tmp / "_pdfs"
            pdf_dir.mkdir(exist_ok=True)
            pdfs: list[Path] = []

            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    context = browser.new_context()
                    page = context.new_page()
                    for i, html in enumerate(files, 1):
                        if self.cancelled:
                            self.log("Cancelled.")
                            self.done_q.put(("error", "Cancelled"))
                            return
                        rel = html.relative_to(tmp)
                        self.log(f"[{i}/{len(files)}] {rel}")
                        pdf_path = pdf_dir / f"{i:05d}.pdf"
                        try:
                            render_html_to_pdf(page, html, pdf_path)
                            pdfs.append(pdf_path)
                        except Exception as e:
                            self.log(f"  ! Skipped ({e})")
                        self.progress(i, len(files))
                finally:
                    browser.close()

            if not pdfs:
                raise RuntimeError("No pages were rendered successfully")

            if len(pdfs) == 1:
                shutil.copy(pdfs[0], self.out_pdf)
            else:
                self.log(f"Merging {len(pdfs)} PDFs → {self.out_pdf.name}")
                merge_pdfs(pdfs, self.out_pdf)

            self.log(f"Saved: {self.out_pdf}")
            self.done_q.put(("ok", str(self.out_pdf)))
        except Exception as e:
            self.log(f"Error: {e}")
            self.done_q.put(("error", str(e)))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("ZIP → PDF")
        root.geometry("780x600")

        self.zip_path = tk.StringVar()
        self.out_pdf = tk.StringVar()
        self.mode = tk.StringVar(value="merge")
        self.subfolder = tk.StringVar()
        self.single_html = tk.StringVar()

        self.log_q: queue.Queue[str] = queue.Queue()
        self.progress_q: queue.Queue[tuple[int, int]] = queue.Queue()
        self.done_q: queue.Queue[tuple[str, str]] = queue.Queue()
        self.job: ConvertJob | None = None
        self.worker: threading.Thread | None = None

        self._build_ui()
        self._poll()

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}
        frm = ttk.Frame(self.root)
        frm.pack(fill="both", expand=True, padx=12, pady=12)

        ttk.Label(frm, text="ZIP file:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.zip_path).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Browse…", command=self._pick_zip).grid(row=0, column=2, **pad)

        ttk.Label(frm, text="Output PDF:").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.out_pdf).grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Save as…", command=self._pick_out).grid(row=1, column=2, **pad)

        mode_box = ttk.LabelFrame(frm, text="Mode")
        mode_box.grid(row=2, column=0, columnspan=3, sticky="ew", **pad)
        ttk.Radiobutton(
            mode_box, text="Merge all HTML files into one PDF",
            variable=self.mode, value="merge", command=self._update_mode,
        ).pack(anchor="w", padx=8, pady=2)
        ttk.Radiobutton(
            mode_box, text="Single HTML file only",
            variable=self.mode, value="single", command=self._update_mode,
        ).pack(anchor="w", padx=8, pady=2)

        self.sub_label = ttk.Label(frm, text="Subfolder filter (optional):")
        self.sub_entry = ttk.Entry(frm, textvariable=self.subfolder)
        self.sub_label.grid(row=3, column=0, sticky="w", **pad)
        self.sub_entry.grid(row=3, column=1, columnspan=2, sticky="ew", **pad)

        self.single_label = ttk.Label(frm, text="HTML in ZIP:")
        self.single_combo = ttk.Combobox(frm, textvariable=self.single_html, state="readonly")
        self.single_label.grid(row=4, column=0, sticky="w", **pad)
        self.single_combo.grid(row=4, column=1, columnspan=2, sticky="ew", **pad)

        self.progress_bar = ttk.Progressbar(frm, mode="determinate")
        self.progress_bar.grid(row=5, column=0, columnspan=3, sticky="ew", **pad)
        self.status = ttk.Label(frm, text="Ready")
        self.status.grid(row=6, column=0, columnspan=3, sticky="w", **pad)

        self.log = scrolledtext.ScrolledText(frm, height=16, wrap="word")
        self.log.grid(row=7, column=0, columnspan=3, sticky="nsew", **pad)

        btns = ttk.Frame(frm)
        btns.grid(row=8, column=0, columnspan=3, sticky="e", **pad)
        self.cancel_btn = ttk.Button(btns, text="Cancel", command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="right", padx=4)
        self.convert_btn = ttk.Button(btns, text="Convert", command=self._start)
        self.convert_btn.pack(side="right", padx=4)

        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(7, weight=1)
        self._update_mode()

    def _update_mode(self) -> None:
        if self.mode.get() == "single":
            self.single_label.grid()
            self.single_combo.grid()
            self.sub_label.grid_remove()
            self.sub_entry.grid_remove()
        else:
            self.sub_label.grid()
            self.sub_entry.grid()
            self.single_label.grid_remove()
            self.single_combo.grid_remove()

    def _pick_zip(self) -> None:
        path = filedialog.askopenfilename(
            title="Select ZIP file",
            filetypes=[("ZIP files", "*.zip"), ("All files", "*.*")],
        )
        if not path:
            return
        self.zip_path.set(path)
        self._scan_zip(Path(path))
        if not self.out_pdf.get():
            self.out_pdf.set(str(Path(path).with_suffix(".pdf")))

    def _pick_out(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save PDF as",
            defaultextension=".pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if path:
            self.out_pdf.set(path)

    def _scan_zip(self, zip_path: Path) -> None:
        try:
            with zipfile.ZipFile(zip_path) as zf:
                names = [
                    n for n in zf.namelist()
                    if n.lower().endswith((".html", ".htm")) and not n.endswith("/")
                ]
        except Exception as e:
            messagebox.showerror("Error", f"Cannot read ZIP: {e}")
            return
        names.sort(key=lambda n: (Path(n).name.lower() != "index.html", n.lower()))
        self.single_combo["values"] = names
        if names:
            self.single_combo.current(0)
        self._log(f"ZIP contains {len(names)} HTML file(s)")

    def _start(self) -> None:
        if not self.zip_path.get():
            messagebox.showwarning("Missing", "Pick a ZIP file")
            return
        if not self.out_pdf.get():
            messagebox.showwarning("Missing", "Pick an output PDF path")
            return
        if sync_playwright is None:
            messagebox.showerror(
                "Missing dependency",
                "playwright is not installed.\n\n"
                "Run:\n  pip install playwright pypdf\n  playwright install chromium",
            )
            return
        if PdfWriter is None:
            messagebox.showerror(
                "Missing dependency",
                "pypdf is not installed.\nRun: pip install pypdf",
            )
            return

        self.log.delete("1.0", "end")
        self.progress_bar["value"] = 0
        self.convert_btn["state"] = "disabled"
        self.cancel_btn["state"] = "normal"

        self.job = ConvertJob(
            zip_path=Path(self.zip_path.get()),
            mode=self.mode.get(),
            out_pdf=Path(self.out_pdf.get()),
            single_html=self.single_html.get() or None,
            subfolder=self.subfolder.get(),
            log_q=self.log_q,
            progress_q=self.progress_q,
            done_q=self.done_q,
        )
        self.worker = threading.Thread(target=self.job.run, daemon=True)
        self.worker.start()

    def _cancel(self) -> None:
        if self.job:
            self.job.cancelled = True
            self.status["text"] = "Cancelling…"

    def _poll(self) -> None:
        try:
            while True:
                self._log(self.log_q.get_nowait())
        except queue.Empty:
            pass

        try:
            while True:
                cur, total = self.progress_q.get_nowait()
                self.progress_bar["maximum"] = max(total, 1)
                self.progress_bar["value"] = cur
                self.status["text"] = f"{cur} / {total}"
        except queue.Empty:
            pass

        try:
            status, info = self.done_q.get_nowait()
            self.convert_btn["state"] = "normal"
            self.cancel_btn["state"] = "disabled"
            if status == "ok":
                self.status["text"] = "Done"
                messagebox.showinfo("Done", f"PDF saved to:\n{info}")
            else:
                self.status["text"] = "Failed"
                messagebox.showerror("Failed", info)
        except queue.Empty:
            pass

        self.root.after(100, self._poll)

    def _log(self, msg: str) -> None:
        self.log.insert("end", msg + "\n")
        self.log.see("end")


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
