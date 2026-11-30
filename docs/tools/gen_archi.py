# ATTENTION : générateur initial uniquement. Depuis le 19/11/2026, docs/*.drawio est retouché à la main
# dans draw.io (mise en page) et fait foi : relancer ce script écraserait cette mise en page.
import sys
from xml.sax.saxutils import escape as _e
def escape(s): return _e(s.replace("\n","<br>"), {"\"":"&quot;"})
out = sys.argv[1]
cells = []
nid = [10]
def new_id():
    nid[0] += 1; return f"c{nid[0]}"
C = {"py":"#dae8fc;strokeColor=#6c8ebf","pg":"#e1d5e7;strokeColor=#9673a6","rp":"#f8cecc;strokeColor=#b85450",
     "dbz":"#d5e8d4;strokeColor=#82b366","spark":"#ffe6cc;strokeColor=#d79b00","minio":"#fff2cc;strokeColor=#d6b656",
     "ext":"#f5f5f5;strokeColor=#666666","bi":"#d0cee2;strokeColor=#56517e","mon":"#e6d0de;strokeColor=#996185"}
def lane(label,x,y,w,h,color):
    i=new_id(); cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="swimlane;startSize=26;rounded=1;fillColor={color};fontStyle=1;fontSize=13;opacity=60;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'); return i
def box(label,x,y,c,w=170,h=64,shape="rounded=1;whiteSpace=wrap;html=1;"):
    i=new_id(); cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="{shape}fillColor={C[c]};fontSize=11;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'); return i
def db(label,x,y,c,w=150,h=80): return box(label,x,y,c,w,h,"shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;size=12;")
def edge(a,b,label="",dashed=False,pts=None,extra=""):
    i=new_id(); d="dashed=1;" if dashed else ""
    p=""
    if pts: p='<Array as="points">'+"".join(f'<mxPoint x="{x}" y="{y}"/>' for x,y in pts)+'</Array>'
    cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;fontSize=10;labelBackgroundColor=#ffffff;{d}{extra}" edge="1" parent="1" source="{a}" target="{b}"><mxGeometry relative="1" as="geometry">{p}</mxGeometry></mxCell>')
def text(label,x,y,w,h,size=11,bold=False):
    i=new_id(); cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="text;html=1;whiteSpace=wrap;fontSize={size};{"fontStyle=1;" if bold else ""}align=left;verticalAlign=top;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')

text("Sport Data Solution – POC Avantages sportifs : diagramme de flux de données",20,10,1200,30,18,True)
lane("1. Sources & génération",20,50,300,620,"#eeeeee")
lane("2. Événements Strava & streaming",340,50,460,620,"#f8cecc")
lane("3. Lakehouse (Spark + Delta Lake sur MinIO)",820,50,620,620,"#fff2cc")
lane("4. Restitution",1460,50,250,620,"#d0cee2")
lane("5. Qualité & monitoring (transverse)",20,690,1690,190,"#e6d0de")

gen = box("Générateur « Strava-like » (Python)\nactivités sportives + trajets\ndomicile-travail : 12 mois (init)\n+ injection live (service live)",60,90,"py",220,80)
pg  = db("PostgreSQL – sport_source\nRH + historique (append), paramètres,\nnotifications, consentements Strava",60,205,"pg",220,100)
rhl = box("sportdata-init (Python, reste actif)\nchaque étape → son test :\nmigrations SQL → test_migrations\nrh_loader → test_rh, test_referentiels\nstrava_topic → test_strava_topic\nhistorique → test_activites\nmetabase_provision → test_metabase\nchaque nuit 4 h : synchro RH (append)",40,330,"py",260,150)
xls = box("Fichiers RH & Sport\n(.xlsx)",40,540,"ext",120,60)
api = box("API BAN + OSRM\n[interchangeable\nGoogle Maps]",175,540,"ext",130,70)

col = box("strava-collector (Python)\nmode production : actif si\nSTRAVA_CLIENT_ID (.env)",370,225,"dbz",170,70)
sta = box("API Strava\n(OAuth, consentement\nde chaque salarié)",370,330,"ext",170,64)
rp  = box("Redpanda\ntopic strava.activites\n(rétention illimitée)",600,225,"rp",180,74,"shape=cylinder3;direction=south;whiteSpace=wrap;html=1;boundedLbl=1;size=14;")
sn  = box("slack-notifier (Python)\nconsumer group",600,95,"py",180,60)
sl  = box("Slack\n#sport-challenge",370,95,"ext",170,60)
rpc = box("Redpanda Console\n(topics, lag)",600,340,"rp",180,50)

ss  = box("Spark Structured Streaming\nstream_bronze.py",850,215,"spark",200,60)
br  = db("Delta bronze\n(événements Strava bruts)",1100,80,"minio",170,80)
sv  = db("Delta silver\n(activités + trajets,\nMERGE sans doublon)",1100,215,"minio",170,80)
gj  = box("Spark – pipeline.py (gold)\nrecalcul auto si source ou\nparamètre change :\ntest_silver (Soda) → calcul\n(règle 50 % jours ouvrés)\n→ test_gold_calcul → publication\n→ test_gold_publie",1095,320,"spark",185,130)
gd  = db("Delta gold\navantages, trajet_mensuel,\nKPI (time travel)",1290,200,"minio",145,90)
ref1= db("MinIO referentiels/\nentreprise\n(RH + distances)",850,520,"minio",180,90)
ref2= db("MinIO referentiels/\nsportif",1100,520,"minio",170,90)
par = box("Paramètres (taux,\nseuils) modifiables\n→ recalcul historique",1295,520,"ext",135,70)

dwh = db("PostgreSQL – dwh.gold\n(vues KPI sans\nPII superflue)",1480,350,"pg",210,100)
mb  = box("Metabase\nTableau de bord KPI\n(provisionné par sportdata-init)",1485,530,"bi",200,70)
adm = box("Adminer\nadministration PostgreSQL\n(sport_source, dwh)",1485,95,"ext",200,60)

mon = db("PostgreSQL – dwh.monitoring\npipeline_run (étapes, tests),\ndq_result, run_log (logs)",640,750,"pg",230,100)
soda= box("Tests du pipeline après\nchaque étape : Soda Core\n+ contrôles métier",320,765,"py",200,64)
gra = box("Grafana\nétapes et tests, volumétrie,\nqualité, diagnostic (logs)",1000,765,"mon",210,70)
al  = box("Alerting Grafana\ntest ou étape en échec,\nretard → lien vers les logs",1300,765,"mon",190,70)
text("Chaque étape et chaque test (init, streaming, gold, notifier) écrit son run : statut, durée, volumes et logs. Arrêt du cycle au premier échec.",60,770,240,90,10)

edge(pg,gen,"salariés,\ndistances",True)
edge(gen,rp,"publie (JSON)",pts=[(320,130),(320,200),(575,200),(575,240)],extra="exitX=1;exitY=0.5;entryX=0;entryY=0.2;")
edge(xls,rhl,"lecture",extra="exitX=0.5;exitY=0;entryX=0.2;entryY=1;")
edge(rhl,api,"distance",extra="exitX=0.8;exitY=1;entryX=0.5;entryY=0;")
edge(rhl,pg,"migrations,\nRH (append)")
edge(sta,col,"activités\n(commute)")
edge(col,rp,"publie (JSON)")
edge(rp,sn,"lit le topic")
edge(sn,sl,"envoi")
edge(rp,ss,"lit le topic")
edge(ss,br,"écrit (append)",extra="exitX=0.5;exitY=0;entryX=0;entryY=0.5;")
edge(br,sv,"merge")
edge(sv,gj,"lit")
edge(rhl,ref1,"Parquet",pts=[(810,383),(810,565)],extra="exitX=1;exitY=0.33;entryX=0;entryY=0.5;")
edge(rhl,ref2,"Parquet",pts=[(330,448),(330,650),(1185,650)],extra="exitX=1;exitY=0.83;entryX=0.5;entryY=1;")
edge(ref1,gj,"récupère le\nréférentiel entreprise",extra="exitX=0.5;exitY=0;entryX=0;entryY=0.5;")
edge(ref2,gj,"référentiel\nsportif",extra="exitX=0.5;exitY=0;entryX=0.5;entryY=1;")
edge(par,gj,"lu à chaque run",True,extra="exitX=0.5;exitY=0;entryX=1;entryY=0.85;")
edge(gj,gd,"écrit",extra="exitX=1;exitY=0.25;entryX=0.5;entryY=1;")
edge(gj,dwh,"JDBC",extra="exitX=1;exitY=0.6;entryX=0;entryY=0.6;")
edge(dwh,mb,"SQL lecture seule")
edge(adm,dwh,"administration",True)
edge(rp,rpc,"",True)
edge(soda,mon,"résultats + logs")
edge(mon,gra,"SQL")
edge(gra,al,"")

xml = f'''<mxfile host="app.diagrams.net"><diagram id="flux" name="Flux de données"><mxGraphModel dx="1600" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1720" pageHeight="900" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>{"".join(cells)}</root></mxGraphModel></diagram></mxfile>'''
open(out,"w").write(xml)
print("ok", len(cells))
