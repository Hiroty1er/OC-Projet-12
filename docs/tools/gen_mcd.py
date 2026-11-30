# ATTENTION : générateur initial uniquement. Depuis le 19/11/2026, docs/*.drawio est retouché à la main
# dans draw.io (mise en page) et fait foi : relancer ce script écraserait cette mise en page.
import sys
from xml.sax.saxutils import escape as _e
def esc(s): return _e(s, {"\"":"&quot;"})
cells=[]; n=[10]
def nid(): n[0]+=1; return f"m{n[0]}"
def entity(name, fields, x, y, w=230):
    i=nid(); h=26+18*len(fields)+8
    body="<br>".join(fields)
    html=f"<b>{name}</b><hr>{body}"
    cells.append(f'<mxCell id="{i}" value="{esc(html)}" style="rounded=0;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacingLeft=6;fillColor=#dae8fc;strokeColor=#6c8ebf;fontSize=11;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    return i
def assoc(name,x,y,attrs=""):
    i=nid(); v=f"<b>{name}</b>"+(f"<br><i>{attrs}</i>" if attrs else "")
    cells.append(f'<mxCell id="{i}" value="{esc(v)}" style="ellipse;whiteSpace=wrap;html=1;fillColor=#fff2cc;strokeColor=#d6b656;fontSize=11;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="120" height="56" as="geometry"/></mxCell>')
    return i
def link(a,b,card,extra=""):
    i=nid()
    cells.append(f'<mxCell id="{i}" value="{esc(card)}" style="endArrow=none;html=1;fontSize=12;fontStyle=1;labelBackgroundColor=#ffffff;{extra}" edge="1" parent="1" source="{a}" target="{b}"><mxGeometry relative="1" as="geometry"/></mxCell>')
def title(t,x,y,w=900,size=18):
    i=nid(); cells.append(f'<mxCell id="{i}" value="{esc(t)}" style="text;html=1;fontSize={size};fontStyle=1;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="30" as="geometry"/></mxCell>')

title("MCD – POC Avantages sportifs (notation Merise)",20,10)
bu  = entity("BUSINESS_UNIT",["<u>id_bu</u>","libelle"],40,80,180)
ct  = entity("TYPE_CONTRAT",["<u>id_contrat</u>","libelle"],40,330,180)
md  = entity("MOYEN_DEPLACEMENT",["<u>id_moyen</u>","libelle","est_sportif","categorie_distance"],40,560,200)
sal = entity("SALARIE",["<u>id_salarie</u>","nom","prenom","date_naissance","date_embauche","salaire_brut","nb_jours_cp","adresse_domicile","present_dans_fichier","vu_le"],440,280)
hist= entity("SALARIE_HISTORIQUE",["<u>id_version</u>","valeurs métier (copie)","empreinte (SHA-256)","charge_le"],700,60,210)
cons= entity("STRAVA_CONSENTEMENT",["athlete_id","refresh_token (secret)","scope","consenti_le","revoque_le"],40,720,200)
sp  = entity("SPORT",["<u>id_sport</u>","libelle","avec_distance"],1020,280,190)
act = entity("ACTIVITE (événement Strava)",["<u>id_activite</u>","date_debut","date_fin","distance_m (nullable)","commentaire","trajet_domicile_travail","source","emis_le"],760,560)
vt  = entity("VALIDATION_TRAJET",["<u>id_validation</u>","distance_km","duree_s","provider","date_calcul","statut"],440,620)
nt  = entity("NOTIFICATION_SLACK",["<u>id_notification</u>","message","date_envoi","statut"],1100,620)
par = entity("PARAMETRE",["<u>cle</u>","<u>date_effet</u>","valeur","description"],1020,60,190)

a1=assoc("APPARTIENT",260,170); link(sal,a1,"1,1"); link(a1,bu,"0,n")
a2=assoc("EST_SOUS",260,340); link(sal,a2,"1,1"); link(a2,ct,"0,n")
a3=assoc("SE_DEPLACE",260,500); link(sal,a3,"1,1"); link(a3,md,"0,n")
a4=assoc("DECLARE",790,300); link(sal,a4,"0,1"); link(a4,sp,"0,n")
a5=assoc("REALISE",620,470); link(sal,a5,"0,n"); link(a5,act,"1,1")
a6=assoc("CONCERNE",1000,460); link(act,a6,"1,1"); link(a6,sp,"0,n")
a7=assoc("CONTROLE",440,500); link(sal,a7,"0,n"); link(a7,vt,"1,1")
a8=assoc("NOTIFIE",980,700); link(act,a8,"0,1"); link(a8,nt,"1,1")
a9=assoc("VERSIONNE",680,200); link(sal,a9,"1,n"); link(a9,hist,"1,1")
a10=assoc("CONSENT",260,690); link(sal,a10,"0,1","exitX=0;exitY=1;exitDx=0;exitDy=0;"); link(a10,cons,"1,1")

i=nid(); cells.append(f'<mxCell id="{i}" value="{esc("<b>Règles de gestion</b><br>• Un salarié appartient à 1 BU, a 1 contrat et 1 moyen de déplacement déclaré.<br>• Un salarié déclare 0 ou 1 sport (fichier Sport).<br>• Une activité Strava (simulée ou API) est réalisée par 1 salarié et concerne 1 sport (type) ; elle est publiée dans Redpanda puis historisée dans Delta (pas de table SQL).<br>• trajet_domicile_travail : trajet aller ou retour ; un mois est conforme si ≥ 50 % des jours ouvrés ont un trajet (prime au prorata des mois conformes).<br>• Chaque changement d&#39;un salarié dans les fichiers RH ajoute 1 version (SALARIE_HISTORIQUE, ajout seul) ; rien n&#39;est supprimé.<br>• Un salarié donne 0 ou 1 consentement Strava (mode API).<br>• distance_m est vide pour les sports sans distance (escalade, judo…).<br>• Le calcul domicile→bureau est historisé (VALIDATION_TRAJET) à chaque changement de résultat, sans doublon.<br>• PARAMETRE est versionné par date_effet (taux prime, seuils km, nb activités…) : modifier une valeur → recalcul de l&#39;historique.<br>• Une activité génère au plus 1 notification Slack.")}" style="rounded=1;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacingLeft=8;fillColor=#f5f5f5;strokeColor=#666666;fontSize=11;" vertex="1" parent="1"><mxGeometry x="1260" y="60" width="400" height="330" as="geometry"/></mxCell>')

xml=f'<mxfile host="app.diagrams.net"><diagram id="mcd" name="MCD"><mxGraphModel dx="1600" dy="900" grid="1" gridSize="10" page="1" pageScale="1" pageWidth="1700" pageHeight="900"><root><mxCell id="0"/><mxCell id="1" parent="0"/>{"".join(cells)}</root></mxGraphModel></diagram></mxfile>'
open(sys.argv[1],"w").write(xml); print("ok")
