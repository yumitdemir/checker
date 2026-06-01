#!/usr/bin/env python3
"""
Simple local dashboard for the Shopify finder.
Run: python3 dashboard.py
Then open http://localhost:8080 in your browser.
"""

import csv
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

INPUT_CSV = "dsers-reviews-shortlist(dsers-reviews-5338).csv"
OUTPUT_CSV = "shopify_sites.csv"
PROGRESS_CSV = "progress.csv"
MANY_PRODUCTS_THRESHOLD = 25  # <-- change this to adjust the "many products" filter


def load_csv_as_dicts(filepath):
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return list(reader)


def get_stats():
    total = 0
    if os.path.exists(INPUT_CSV):
        try:
            import pandas as pd

            df = pd.read_csv(INPUT_CSV, encoding="latin1")
            total = df["store_name"].dropna().astype(str).nunique()
        except Exception:
            pass

    progress = load_csv_as_dicts(PROGRESS_CSV)
    results = load_csv_as_dicts(OUTPUT_CSV)
    processed = len(progress)
    found = len(results)
    remaining = max(0, total - processed)

    small_products = []
    many_products = []
    for row in results:
        try:
            count = int(row.get("product_count", ""))
            if count > MANY_PRODUCTS_THRESHOLD:
                many_products.append(row)
            else:
                small_products.append(row)
        except (ValueError, TypeError):
            small_products.append(row)

    return {
        "total": total,
        "processed": processed,
        "found": found,
        "remaining": remaining,
        "progress": progress,
        "results": results,
        "small_products": small_products,
        "many_products": many_products,
    }


def build_dashboard_html():
    stats = get_stats()

    small_rows = ""
    for i, row in enumerate(reversed(stats["small_products"]), start=1):
        count_val = row.get("product_count", "")
        if count_val != "":
            count_display = f"{count_val}"
        else:
            count_display = '<span class="badge missing">N/A</span>'
        store_key = row.get("store_name", "").replace("'", "\\'")
        small_rows += (
            f'<tr data-store="{store_key}">'
            f'<td><input type="checkbox" class="store-check" data-store="{store_key}"></td>'
            f"<td>{i}</td>"
            f"<td>{row.get('store_name', '')}</td>"
            f"<td class='truncate'><a href='{row.get('website_url', '')}' target='_blank'>{row.get('website_url', '')}</a></td>"
            f"<td>{count_display}</td>"
            f"<td><a href='{row.get('google_ads_lib', '')}' target='_blank'>Google Ads</a></td>"
            f"<td><a href='{row.get('meta_ads_lib', '')}' target='_blank'>Meta Ads</a></td>"
            f"<td><a href='{row.get('trustpilot_url', '')}' target='_blank'>Trustpilot</a></td>"
            f"</tr>"
        )
    if not small_rows:
        small_rows = '<tr><td colspan="8" style="text-align:center;color:#888;">No Shopify sites with <= 25 products yet.</td></tr>'

    many_rows = ""
    for i, row in enumerate(reversed(stats["many_products"]), start=1):
        count_val = row.get("product_count", "")
        store_key = row.get("store_name", "").replace("'", "\\'")
        many_rows += (
            f'<tr data-store="{store_key}">'
            f'<td><input type="checkbox" class="store-check" data-store="{store_key}"></td>'
            f"<td>{i}</td>"
            f"<td>{row.get('store_name', '')}</td>"
            f"<td class='truncate'><a href='{row.get('website_url', '')}' target='_blank'>{row.get('website_url', '')}</a></td>"
            f"<td><strong>{count_val}</strong></td>"
            f"<td><a href='{row.get('google_ads_lib', '')}' target='_blank'>Google Ads</a></td>"
            f"<td><a href='{row.get('meta_ads_lib', '')}' target='_blank'>Meta Ads</a></td>"
            f"<td><a href='{row.get('trustpilot_url', '')}' target='_blank'>Trustpilot</a></td>"
            f"</tr>"
        )
    if not many_rows:
        many_rows = '<tr><td colspan="8" style="text-align:center;color:#888;">No stores with >25 products yet.</td></tr>'

    progress_rows = ""
    for i, row in enumerate(reversed(stats["progress"]), start=1):
        status = row.get("status", "")
        if status == "shopify_found":
            badge = '<span class="badge found">Found</span>'
        elif status == "not_found":
            badge = '<span class="badge not-found">Not Found</span>'
        elif status == "no_search_results":
            badge = '<span class="badge no-results">No Results</span>'
        else:
            badge = f'<span class="badge">{status}</span>'
        progress_rows += (
            f"<tr>"
            f"<td>{i}</td>"
            f"<td>{row.get('store_name', '')}</td>"
            f"<td>{badge}</td>"
            f"<td>{row.get('processed_at', '')}</td>"
            f"</tr>"
        )
    if not progress_rows:
        progress_rows = '<tr><td colspan="4" style="text-align:center;color:#888;">No progress data yet.</td></tr>'

    html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Shopify Finder Dashboard</title>
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: #f4f6f8;
    color: #1a1a1a;
    margin: 0;
    padding: 20px;
  }}
  h1 {{ margin-top: 0; font-size: 1.5rem; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 16px;
    margin-bottom: 24px;
  }}
  .card {{
    background: #fff;
    border-radius: 10px;
    padding: 18px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
  }}
  .card .label {{ font-size: 0.85rem; color: #666; text-transform: uppercase; letter-spacing: 0.5px; }}
  .card .value {{ font-size: 1.8rem; font-weight: 700; margin-top: 6px; }}
  .card.found .value {{ color: #27ae60; }}
  .card.remaining .value {{ color: #e67e22; }}
  .card.total .value {{ color: #2980b9; }}
  .card.processed .value {{ color: #8e44ad; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
  th, td {{ padding: 12px 14px; text-align: left; border-bottom: 1px solid #eee; font-size: 0.92rem; }}
  th {{ background: #f8f9fb; font-weight: 600; color: #555; position: sticky; top: 0; }}
  tr:hover {{ background: #fafafa; }}
  a {{ color: #1a73e8; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  a.visited {{ color: #888 !important; text-decoration: line-through !important; opacity: 0.6; }}
  a.visited:hover {{ color: #555 !important; }}
  .section {{ margin-bottom: 32px; }}
  .section h2 {{ font-size: 1.1rem; margin-bottom: 10px; color: #333; }}
  .badge {{ display: inline-block; padding: 3px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: 600; }}
  .badge.found {{ background: #d4edda; color: #155724; }}
  .badge.not-found {{ background: #f8d7da; color: #721c24; }}
  .badge.no-results {{ background: #fff3cd; color: #856404; }}
  .badge.missing {{ background: #fce4ec; color: #880e4f; }}
  .refresh {{ margin-bottom: 20px; }}
  .refresh button {{
    background: #1a73e8; color: #fff; border: none; padding: 10px 18px;
    border-radius: 6px; font-size: 0.95rem; cursor: pointer;
  }}
  .refresh button:hover {{ background: #1557b0; }}
  .truncate {{ max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .toggle-btn {{
    background: #fff; color: #1a73e8; border: 1px solid #1a73e8; padding: 8px 14px;
    border-radius: 6px; font-size: 0.9rem; cursor: pointer; margin-bottom: 10px;
  }}
  .toggle-btn:hover {{ background: #1a73e8; color: #fff; }}
  .hidden {{ display: none; }}
  input[type="checkbox"] {{
    width: 18px;
    height: 18px;
    cursor: pointer;
    accent-color: #1a73e8;
  }}
  tr.checked-good td {{
    background-color: #e8f5e9 !important;
  }}
</style>
<meta http-equiv="refresh" content="10">
</head>
<body>
<h1>Shopify Finder Dashboard</h1>
<div class="refresh"><button onclick="location.reload()">Refresh Data</button></div>

<div class="grid">
  <div class="card total">
    <div class="label">Total Stores</div>
    <div class="value">{stats["total"]}</div>
  </div>
  <div class="card processed">
    <div class="label">Processed</div>
    <div class="value">{stats["processed"]}</div>
  </div>
  <div class="card found">
    <div class="label">Shopify Found</div>
    <div class="value">{stats["found"]}</div>
  </div>
  <div class="card remaining">
    <div class="label">Remaining</div>
    <div class="value">{stats["remaining"]}</div>
  </div>
</div>

<div class="section">
  <h2>Found Shopify Sites ({len(stats["small_products"])})</h2>
  <div style="overflow-x:auto;">
    <table>
      <thead>
        <tr>
          <th><input type="checkbox" id="toggle-all-small" title="Toggle all"></th>
          <th>#</th>
          <th>Store Name</th>
          <th>Website</th>
          <th>Products</th>
          <th>Google Ads</th>
          <th>Meta Ads</th>
          <th>Trustpilot</th>
        </tr>
      </thead>
      <tbody>
        {small_rows}
      </tbody>
    </table>
  </div>
</div>

<div class="section">
  <h2>Stores with Many Products ({len(stats["many_products"])}) — threshold >{MANY_PRODUCTS_THRESHOLD}</h2>
  <button class="toggle-btn" onclick="toggleMany()">Toggle View</button>
  <div id="many-products" class="hidden">
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th><input type="checkbox" id="toggle-all-many" title="Toggle all"></th>
            <th>#</th>
            <th>Store Name</th>
            <th>Website</th>
            <th>Product Count</th>
            <th>Google Ads</th>
            <th>Meta Ads</th>
            <th>Trustpilot</th>
          </tr>
        </thead>
        <tbody>
          {many_rows}
        </tbody>
      </table>
    </div>
  </div>
</div>

<div class="section">
  <h2>Progress Log ({stats["processed"]})</h2>
  <button class="toggle-btn" onclick="toggleProgress()">Toggle View</button>
  <div id="progress-log" class="hidden">
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Store Name</th>
            <th>Status</th>
            <th>Processed At</th>
          </tr>
        </thead>
        <tbody>
          {progress_rows}
        </tbody>
      </table>
    </div>
  </div>
</div>

<script>
  (function() {{
    const key = 'visited_links_v1';
    function getVisited() {{
      try {{
        const raw = localStorage.getItem(key);
        return raw ? new Set(JSON.parse(raw)) : new Set();
      }} catch (e) {{ return new Set(); }}
    }}
    function saveVisited(set) {{
      try {{ localStorage.setItem(key, JSON.stringify(Array.from(set))); }} catch (e) {{}}
    }}
    document.body.addEventListener('click', function(e) {{
      const a = e.target.closest('a');
      if (!a) return;
      const href = a.getAttribute('href');
      if (!href || href.startsWith('#')) return;
      const visited = getVisited();
      visited.add(href);
      saveVisited(visited);
      a.classList.add('visited');
    }});
    const visited = getVisited();
    document.querySelectorAll('a[href]').forEach(function(a) {{
      const href = a.getAttribute('href');
      if (visited.has(href)) {{
        a.classList.add('visited');
      }}
    }});
  }})();
  function toggleMany() {{
    const el = document.getElementById('many-products');
    el.classList.toggle('hidden');
  }}
  function toggleProgress() {{
    const el = document.getElementById('progress-log');
    el.classList.toggle('hidden');
  }}

  // Checkbox tracking for "good" stores
  (function() {{
    const CHECK_KEY = 'good_stores_v1';
    function getChecked() {{
      try {{ return new Set(JSON.parse(localStorage.getItem(CHECK_KEY) || '[]')); }} catch(e) {{ return new Set(); }}
    }}
    function saveChecked(set) {{
      try {{ localStorage.setItem(CHECK_KEY, JSON.stringify(Array.from(set))); }} catch(e) {{}}
    }}

    function applyCheckboxes() {{
      const checked = getChecked();
      document.querySelectorAll('.store-check').forEach(function(cb) {{
        const store = cb.getAttribute('data-store');
        cb.checked = checked.has(store);
        const tr = cb.closest('tr');
        if (tr) {{
          if (cb.checked) tr.classList.add('checked-good');
          else tr.classList.remove('checked-good');
        }}
      }});
    }}

    document.body.addEventListener('change', function(e) {{
      if (e.target.classList.contains('store-check')) {{
        const store = e.target.getAttribute('data-store');
        const checked = getChecked();
        if (e.target.checked) checked.add(store);
        else checked.delete(store);
        saveChecked(checked);
        const tr = e.target.closest('tr');
        if (tr) {{
          if (e.target.checked) tr.classList.add('checked-good');
          else tr.classList.remove('checked-good');
        }}
      }}

      // Toggle-all for small products
      if (e.target.id === 'toggle-all-small') {{
        const checked = e.target.checked;
        const set = getChecked();
        document.querySelectorAll('.section:nth-of-type(2) .store-check').forEach(function(cb) {{
          cb.checked = checked;
          const store = cb.getAttribute('data-store');
          if (checked) set.add(store);
          else set.delete(store);
          const tr = cb.closest('tr');
          if (tr) {{
            if (checked) tr.classList.add('checked-good');
            else tr.classList.remove('checked-good');
          }}
        }});
        saveChecked(set);
      }}

      // Toggle-all for many products
      if (e.target.id === 'toggle-all-many') {{
        const checked = e.target.checked;
        const set = getChecked();
        document.querySelectorAll('#many-products .store-check').forEach(function(cb) {{
          cb.checked = checked;
          const store = cb.getAttribute('data-store');
          if (checked) set.add(store);
          else set.delete(store);
          const tr = cb.closest('tr');
          if (tr) {{
            if (checked) tr.classList.add('checked-good');
            else tr.classList.remove('checked-good');
          }}
        }});
        saveChecked(set);
      }}
    }});

    applyCheckboxes();
  }})();
</script>

</body>
</html>
"""
    return html


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            html = build_dashboard_html()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass  # suppress request logs for cleaner console


if __name__ == "__main__":
    port = 8080
    server = HTTPServer(("", port), Handler)
    print(f"Dashboard running at http://localhost:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()
