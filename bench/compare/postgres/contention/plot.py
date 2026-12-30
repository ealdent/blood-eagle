"""Plot scheduling.csv as a self-contained SVG. The vertical scale is logarithmic."""
import csv
import math
import sys
from xml.sax.saxutils import escape

rows = list(csv.DictReader(sys.stdin))
series = {"original": ("#a34225", "Original sweep"), "longer": ("#4458a5", "Longer repeat"),
          "fresh": ("#007871", "Fresh run")}
ink,muted="#132e41","#4e6371"
print("""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 530" width="920" height="530"
role="img" aria-labelledby="title desc">
<title id="title">Database CPU scheduling and throughput in paired runs</title>
<desc id="desc">Each mark compares one round using the two original releases.
Positive horizontal differences indicate more PostgreSQL CPU time lost during the Phoenix run.
A rate ratio above one favors Blood Eagle. Hover over a point for the measured values.</desc>
<rect width="920" height="530" fill="#fff"/>
<g font-family="system-ui, sans-serif" font-size="15">""")


def label(x,y,msg,anchor="start",color=ink,size=15,weight=400):
    print(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{color}" '
          f'font-weight="{weight}">{escape(msg)}</text>')


def mark(x,y,key,title=""):
    print(f'<g transform="translate({x:.2f} {y:.2f})" fill="{series[key][0]}" fill-opacity=".84" '
          'stroke="white" stroke-width="1.2">')
    if title:
        print("<title>"+escape(title)+"</title>")
    print({"original":'<circle r="7"/>',"longer":'<rect x="-6" y="-6" width="12" height="12"/>',
           "fresh":'<path d="M0 -9 L8 6 L-8 6Z"/>'}[key])
    print("</g>")


def xy(row):
    diff=float(row["phoenix_db_steal_pct"])-float(row["eagle_db_steal_pct"])
    rate=float(row["eagle_ops_s"])/float(row["phoenix_ops_s"])
    return diff,rate


xbound=max(20,math.ceil(max(abs(xy(row)[0]) for row in rows)/5)*5)
ybound=max(2,math.ceil(max(abs(math.log2(xy(row)[1])) for row in rows)))
sx=lambda x: 485+x*390/xbound
sy=lambda y: 264-math.log2(y)*166/ybound
label(28,34,"CPU steal and request rate",size=22,weight=700)
label(28,63,"64 clients  /  8 connections  /  50% reads, 50% updates on one row",color=muted,size=14)
for i,key in enumerate(series):
    x=486+i*146
    mark(x,29,key)
    label(x+12,34,series[key][1],size=14)
print('<rect x="95" y="264" width="390" height="166" fill="#fff2ec"/>')
print('<rect x="485" y="98" width="390" height="166" fill="#eaf7f4"/>')
for i in range(-4,5):
    x=sx(i*xbound/4)
    color=muted if i==0 else "#d3dfe2"
    print(f'<path d="M{x} 98V430" stroke="{color}"/>')
    label(x,454,f"{i*xbound/4:+g}" if i else "0","middle",muted)
for j in range(-ybound,ybound+1):
    y=sy(2**j)
    color=muted if j==0 else "#d3dfe2"
    print(f'<path d="M95 {y}H875" stroke="{color}"/>')
    label(81,y+5,f"{2**j:g}×","end",muted)
label(110,416,"Phoenix led","start","#983816",14,650)
label(860,119,"Blood Eagle led","end","#00635f",14,650)
print('<text text-anchor="middle" transform="translate(24 264) rotate(-90)" fill="#132e41">Rate ratio · Eagle / Phoenix</text>')
label(485,484,"PostgreSQL CPU steal during Phoenix minus Eagle (percentage points)","middle",ink,15,600)
label(95,511,"← Less time lost with Phoenix",color=muted,size=14)
label(875,511,"Less time lost with Blood Eagle →","end",muted,14)
for row in rows:
    diff,rate=xy(row)
    key=row["experiment"]
    mark(sx(diff),sy(rate),key,f"{series[key][1]}, round {row['round']} · {diff:+.2f} points · {rate:.2f}×")
print("</g></svg>")
