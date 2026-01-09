import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import csv, re, threading
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

# -----------------------
# Extraction helpers
# -----------------------
EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
PHONE_RE = re.compile(
    r"(?:(?:\+?\d{1,3}[\s\-\.]?)?(?:\(?\d{2,4}\)?[\s\-\.]?)?\d{3,4}[\s\-\.]?\d{3,4})"
)

CONTACT_HINTS = [
    "contact", "iletisim", "iletişim", "about", "hakk", "support", "yardim", "yardım",
    "connect", "reach", "help", "privacy", "terms"
]

SOCIAL_DOMAINS = {
    "instagram": ["instagram.com"],
    "linkedin": ["linkedin.com"],
    "facebook": ["facebook.com", "fb.com"],
    "x": ["x.com", "twitter.com"],
    "youtube": ["youtube.com", "youtu.be"],
}

def normalize_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u

def same_domain(a: str, b: str) -> bool:
    try:
        return urlparse(a).netloc.lower() == urlparse(b).netloc.lower()
    except:
        return False

def looks_like_contact_url(url: str) -> bool:
    p = (urlparse(url).path or "").lower()
    return any(h in p for h in CONTACT_HINTS)

def extract_social_links(soup: BeautifulSoup, base_url: str):
    found = {k: set() for k in SOCIAL_DOMAINS.keys()}
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        hlow = href.lower()
        for key, domains in SOCIAL_DOMAINS.items():
            if any(d in hlow for d in domains):
                found[key].add(href.split("?")[0])
    return {k: sorted(v) for k, v in found.items()}

def extract_emails_and_phones(text: str):
    emails = sorted(set(EMAIL_RE.findall(text or "")))
    phones_raw = PHONE_RE.findall(text or "")
    # basic cleanup
    phones = []
    for p in phones_raw:
        p2 = re.sub(r"\s+", " ", p).strip()
        if len(re.sub(r"\D", "", p2)) >= 9:  # avoid tiny matches
            phones.append(p2)
    phones = sorted(set(phones))
    return emails, phones

def fetch_html(url: str, timeout=15):
    headers = {"User-Agent": "Mozilla/5.0 (ContactExtractor/1.0)"}
    r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    r.raise_for_status()
    return r.url, r.text  # final_url, html

def discover_contact_pages(soup: BeautifulSoup, start_url: str, max_pages=5):
    """Find likely contact/about links on the page; keep same-domain and de-dup."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        absu = urljoin(start_url, href)
        if not absu.startswith(("http://", "https://")):
            continue
        if not same_domain(absu, start_url):
            continue
        if looks_like_contact_url(absu):
            links.append(absu.split("#")[0])
    # de-dup preserving order
    seen = set()
    out = []
    for u in links:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:max_pages]

# -----------------------
# Core per-website crawl
# -----------------------
def scrape_website(url: str, max_extra_pages: int = 4):
    """
    Visits:
      - homepage
      - up to max_extra_pages "contact/about" pages discovered from homepage
    Extracts emails/phones/social links across visited pages.
    """
    url = normalize_url(url)
    if not url:
        return None

    visited = []
    emails_all, phones_all = set(), set()
    socials_all = {k: set() for k in SOCIAL_DOMAINS.keys()}
    contact_pages = []

    try:
        final_url, html = fetch_html(url)
        visited.append(final_url)
        soup = BeautifulSoup(html, "html.parser")

        # extract from homepage
        text = soup.get_text(" ", strip=True)
        emails, phones = extract_emails_and_phones(text)
        emails_all.update(emails)
        phones_all.update(phones)

        socials = extract_social_links(soup, final_url)
        for k, arr in socials.items():
            socials_all[k].update(arr)

        # discover likely contact/about pages
        contact_pages = discover_contact_pages(soup, final_url, max_pages=max_extra_pages)

        # visit contact pages
        for cp in contact_pages:
            try:
                cp_final, cp_html = fetch_html(cp)
                if cp_final not in visited:
                    visited.append(cp_final)
                cp_soup = BeautifulSoup(cp_html, "html.parser")
                cp_text = cp_soup.get_text(" ", strip=True)
                e2, p2 = extract_emails_and_phones(cp_text)
                emails_all.update(e2)
                phones_all.update(p2)

                socials2 = extract_social_links(cp_soup, cp_final)
                for k, arr in socials2.items():
                    socials_all[k].update(arr)
            except:
                continue

        # format outputs
        row = {
            "website": final_url,
            "emails": "; ".join(sorted(emails_all)) if emails_all else "",
            "phones": "; ".join(sorted(phones_all)) if phones_all else "",
            "instagram": "; ".join(sorted(socials_all["instagram"])) if socials_all["instagram"] else "",
            "linkedin": "; ".join(sorted(socials_all["linkedin"])) if socials_all["linkedin"] else "",
            "facebook": "; ".join(sorted(socials_all["facebook"])) if socials_all["facebook"] else "",
            "x_twitter": "; ".join(sorted(socials_all["x"])) if socials_all["x"] else "",
            "youtube": "; ".join(sorted(socials_all["youtube"])) if socials_all["youtube"] else "",
            "contact_pages_found": "; ".join(contact_pages) if contact_pages else "",
            "pages_visited": "; ".join(visited),
        }
        return row

    except Exception as e:
        return {
            "website": url,
            "emails": "",
            "phones": "",
            "instagram": "",
            "linkedin": "",
            "facebook": "",
            "x_twitter": "",
            "youtube": "",
            "contact_pages_found": "",
            "pages_visited": "",
            "error": str(e),
        }

# -----------------------
# UI
# -----------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Website Contact Extractor")
        self.geometry("980x620")

        self.urls = []
        self.results = []

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="Paste URLs (one per line):").grid(row=0, column=0, sticky="w")
        self.text = tk.Text(top, height=8)
        self.text.grid(row=1, column=0, columnspan=6, sticky="we", pady=(6, 10))

        ttk.Button(top, text="Import CSV", command=self.import_csv).grid(row=2, column=0, sticky="w")
        ttk.Button(top, text="Load From Text", command=self.load_from_text).grid(row=2, column=1, sticky="w", padx=6)

        ttk.Label(top, text="Max contact pages / site:").grid(row=2, column=2, sticky="e")
        self.max_pages_var = tk.StringVar(value="4")
        ttk.Entry(top, textvariable=self.max_pages_var, width=6).grid(row=2, column=3, sticky="w", padx=6)

        self.run_btn = ttk.Button(top, text="Run Extractor", command=self.run)
        self.run_btn.grid(row=2, column=4, sticky="w", padx=6)

        self.export_btn = ttk.Button(top, text="Export CSV", command=self.export_csv, state="disabled")
        self.export_btn.grid(row=2, column=5, sticky="w", padx=6)

        top.columnconfigure(0, weight=1)

        mid = ttk.Frame(self, padding=(10, 0))
        mid.pack(fill="both", expand=True)

        cols = ("website","emails","phones","instagram","linkedin","facebook","x_twitter","youtube","contact_pages_found")
        self.table = ttk.Treeview(mid, columns=cols, show="headings", height=14)
        for c in cols:
            self.table.heading(c, text=c)
            self.table.column(c, width=140 if c != "website" else 220)
        self.table.pack(fill="both", expand=True)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        self.status = ttk.Label(bottom, text="Ready.")
        self.status.pack(side="left")

    def set_status(self, s: str):
        self.status.config(text=s)
        self.update_idletasks()

    def import_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        urls = []
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                for cell in row:
                    cell = (cell or "").strip()
                    if cell and ("." in cell):
                        urls.append(cell)
        self.urls = urls
        self.set_status(f"Loaded {len(self.urls)} URLs from CSV.")

    def load_from_text(self):
        raw = self.text.get("1.0", "end").strip()
        urls = [line.strip() for line in raw.splitlines() if line.strip()]
        self.urls = urls
        self.set_status(f"Loaded {len(self.urls)} URLs from text.")

    def run(self):
        if not self.urls:
            messagebox.showerror("No URLs", "Paste URLs or import a CSV first.")
            return
        try:
            max_pages = int(self.max_pages_var.get().strip())
        except:
            max_pages = 4

        self.results = []
        for item in self.table.get_children():
            self.table.delete(item)

        self.run_btn.config(state="disabled")
        self.export_btn.config(state="disabled")

        def worker():
            total = len(self.urls)
            for i, u in enumerate(self.urls, start=1):
                self.set_status(f"Scraping {i}/{total}: {u}")
                row = scrape_website(u, max_extra_pages=max_pages)
                if row:
                    self.results.append(row)
                    vals = (
                        row.get("website",""),
                        row.get("emails",""),
                        row.get("phones",""),
                        row.get("instagram",""),
                        row.get("linkedin",""),
                        row.get("facebook",""),
                        row.get("x_twitter",""),
                        row.get("youtube",""),
                        row.get("contact_pages_found",""),
                    )
                    self.table.insert("", "end", values=vals)

            self.set_status(f"Done. Scraped {len(self.results)} sites.")
            self.run_btn.config(state="normal")
            self.export_btn.config(state="normal")

        threading.Thread(target=worker, daemon=True).start()

    def export_csv(self):
        if not self.results:
            messagebox.showerror("No results", "Run the extractor first.")
            return
        save_path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV files", "*.csv")])
        if not save_path:
            return

        # Ensure consistent headers
        headers = [
            "website","emails","phones",
            "instagram","linkedin","facebook","x_twitter","youtube",
            "contact_pages_found","pages_visited","error"
        ]
        with open(save_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=headers)
            w.writeheader()
            for r in self.results:
                w.writerow({h: r.get(h, "") for h in headers})

        messagebox.showinfo("Exported", f"Saved:\n{save_path}")

if __name__ == "__main__":
    # Reminder: scraping websites can be subject to site terms/robots policies.
    App().mainloop()
