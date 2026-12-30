"""A script-free chart for repository readers that do not render HTML."""


def preview(pairs):
    rows = [p for p in pairs if p[0]["case"] == "lookup"]
    labels = ["Blood Eagle", "Phoenix"]
    colors = ["#ad2922", "#16657a"]
    out = ['''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 410" role="img" aria-labelledby="title desc">
<title id="title">Blood Eagle vs. Phoenix · JSON lookups per second</title>
<desc id="desc">Medians of six runs on a shared Linux host. The horizontal axis quadruples client count at each step.</desc>
<rect width="1000" height="410" rx="12" fill="#f8f4e9"/>
<g fill="#24221f" font-family="system-ui,sans-serif">
<text x="42" y="53" font-size="30" font-family="Georgia,serif">JSON lookups per second</text>
<text x="42" y="82" font-size="15" fill="#655c50">Six-run medians · Linux loopback · Shared VM</text>''']
    def marker(index, x, y):
        shape = (f'circle cx="{x}" cy="{y:.2f}" r="6"' if index == 0 else
                 f'rect x="{x-6}" y="{y-6:.2f}" width="12" height="12" rx="1"')
        return f'<{shape} stroke="#f8f4e9" stroke-width="2" fill="{colors[index]}"/>'

    for index, (color, label) in enumerate(zip(colors, labels)):
        x = 669 + index * 168
        out.append(marker(index, x, 51))
        out.append(f'<text x="{x+15}" y="57" fill="{color}" font-size="17">{label}</text>')
    for tick in range(5):
        y = 340 - 54 * tick
        label = f"{tick * 20}k" if tick else "0"
        out.append(f'<path d="M91 {y}H955" stroke="#d8cebb"/>')
        out.append(f'<text x="76" y="{y+5}" text-anchor="end" fill="#655c50">{label}</text>')
    for i, pair in enumerate(rows):
        x, n = 138 + 254 * i, pair[0]["clients"]
        clients = "client" if n == 1 else "clients"
        out.append(f'<text x="{x}" y="382" text-anchor="middle">{n} {clients}</text>')
    for i, color in enumerate(colors):
        points = [(138 + 254*j, 340 - 54 * p[i]["ops_s"]/20000, p[i]["ops_s"])
                  for j, p in enumerate(rows)]
        path = " ".join(f"{x},{y:.2f}" for x, y, _ in points)
        out.append(f'<polyline points="{path}" stroke="{color}" stroke-width="4" fill="none"/>')
        for x, y, v in points:
            out.append(marker(i, x, y))
            out.append(f'<text x="{x}" y="{y+(24 if i else -15):.2f}" fill="{color}" '
                       f'font-weight="600" font-size="17" text-anchor="middle">{v:,.0f}</text>')
    return "\n".join(out) + "\n</g>\n</svg>\n"
