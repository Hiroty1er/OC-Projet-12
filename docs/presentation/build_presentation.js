// Support de soutenance – POC Avantages sportifs (Sport Data Solution)
// Généré avec pptxgenjs :  node build_presentation.js <dossier_sortie>
const path = require("path");
const pptxgen = require("pptxgenjs");
const React = require("react");
const ReactDOMServer = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa");
const { applyTheme } = require(process.env.APPLY_THEME || "/skill/scripts/apply_theme.js");

const OUT = process.argv[2] || ".";
const A = (f) => path.join(__dirname, "assets", f);

const THEME = {
  name: "Sport Data Solution",
  headFontFace: "Calibri",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1D2B30", lt1: "FFFFFF", dk2: "12343B", lt2: "E9F5F3",
    accent1: "2A9D8F", accent2: "E76F51", accent3: "F4A261", accent4: "264653",
    accent5: "8AB17D", accent6: "6C757D", hlink: "2A9D8F", folHlink: "264653",
  },
};
const HEX = THEME.colors;
const MUTED = "5B6B70";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
pres.title = "POC Avantages sportifs – Soutenance";
pres.author = "Data engineer – Sport Data Solution";
pres.company = "Sport Data Solution";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;

// ------------------------------------------------------------------ layouts
pres.defineSlideMaster({
  title: "TITRE",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.2, w: 8.4, h: 1.5, fontSize: 48, bold: true,
      color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.85, w: 8.2, h: 1.3, fontSize: 20,
      color: "CADFDB", valign: "top", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENU",
  background: { color: C.background1 },
  margin: [0.5, 0.6, 0.7, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 36, bold: true,
      color: C.text2, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: "Sport Data Solution · POC Avantages sportifs", options: { x: 0.6, y: 7.0, w: 8, h: 0.3, fontSize: 10,
      color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: MUTED, align: "right" },
});
pres.defineSlideMaster({
  title: "CONCLUSION",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 36, bold: true,
      color: C.background1, valign: "middle", align: "left", margin: 0 }, text: "" } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: "CADFDB", align: "right" },
});

// ------------------------------------------------------------------ helpers
async function icon(name, color, size = 256) {
  const svg = ReactDOMServer.renderToStaticMarkup(React.createElement(fa[name], { color: "#" + color, size: String(size) }));
  const buf = await sharp(Buffer.from(svg)).png().toBuffer();
  return "image/png;base64," + buf.toString("base64");
}
const shadow = () => ({ type: "outer", color: "000000", opacity: 0.12, blur: 6, offset: 2, angle: 90 });

async function iconCircle(slide, name, x, y, d, bg = C.accent1, fg = "FFFFFF", id = "") {
  slide.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: bg }, line: { type: "none" }, objectName: `cercle ${id}` });
  const pad = d * 0.24;
  slide.addImage({ data: await icon(name, fg), x: x + pad, y: y + pad, w: d - 2 * pad, h: d - 2 * pad, objectName: `icône ${id}` });
}
function card(slide, x, y, w, h, fill = C.background2, id = "") {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color: fill },
    line: { type: "none" }, shadow: shadow(), objectName: `carte ${id}` });
}
function text(slide, t, opts) { slide.addText(t, { isTextBox: true, margin: 0, color: C.text1, fontSize: 14, ...opts }); }
function bullets(slide, items, opts) {
  slide.addText(items.map((it, i) => ({ text: it, options: { bullet: true, breakLine: i < items.length - 1 } })),
    { isTextBox: true, margin: 0, fontSize: 15, color: C.text1, paraSpaceAfter: 8, valign: "top", ...opts });
}
function contentSlide(section, title) {
  const s = pres.addSlide({ masterName: "CONTENU", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  return s;
}
const chartText = { catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", dataLabelFontFace: "+mn-lt",
  legendFontFace: "+mn-lt", titleFontFace: "+mn-lt", catAxisLabelColor: MUTED, valAxisLabelColor: MUTED,
  catAxisLabelFontSize: 12, valAxisLabelFontSize: 11, dataLabelFontSize: 11, dataLabelColor: HEX.dk1 };

(async () => {
  // =============================================================== CONTEXTE
  pres.addSection({ title: "Contexte" });
  // 1 – Titre
  let s = pres.addSlide({ masterName: "TITRE", sectionTitle: "Contexte" });
  s.addText("POC Avantages sportifs", { placeholder: "title" });
  s.addText("Pipeline de données de bout en bout : architecture, qualité, monitoring et impact financier",
    { placeholder: "body" });
  text(s, "Sport Data Solution · Soutenance data engineer · Novembre 2026",
    { x: 0.8, y: 6.4, w: 8, h: 0.4, fontSize: 14, color: "9FC5BF" });
  const ic = [["FaBicycle", C.accent1], ["FaRunning", C.accent2], ["FaChartLine", C.accent3]];
  for (let i = 0; i < ic.length; i++) await iconCircle(s, ic[i][0], 9.9 + (i % 2) * 1.35, 1.6 + i * 1.45, 1.5, ic[i][1], "FFFFFF", i);
  s.addNotes("Présentation du POC demandé par Juliette : récompenser la pratique sportive des salariés. " +
    "Plan : besoin, données, architecture et pipeline, qualité et monitoring, résultats financiers, démonstration, suites.");

  // 2 – Synthèse
  s = contentSlide("Contexte", "En bref : environ 208 k€ par an, un POC faisable");
  const stats = [
    ["≈ 208 k€", "coût annuel total", "2,6 % de la masse salariale", C.accent2],
    ["62 / 161", "salariés éligibles à la prime", "≈ 122 k€ (au prorata des mois de trajets)", C.accent1],
    ["73 / 161", "salariés éligibles bien-être", "365 jours · ≈ 85 k€", C.accent4],
    ["444 + 38", "tests automatisés + contrôles qualité", "TDD · un test après chaque étape", C.accent3],
  ];
  stats.forEach(([big, lab, sub, col], i) => {
    const x = 0.6 + i * 3.08;
    card(s, x, 1.55, 2.85, 2.9, C.background2, i);
    text(s, big, { x: x + 0.25, y: 1.8, w: 2.4, h: 0.95, fontSize: 40, bold: true, color: col, fontFace: "Calibri" });
    text(s, lab, { x: x + 0.25, y: 2.8, w: 2.4, h: 0.7, fontSize: 16, bold: true, valign: "top" });
    text(s, sub, { x: x + 0.25, y: 3.55, w: 2.4, h: 0.7, fontSize: 14, color: MUTED, valign: "top" });
  });
  await iconCircle(s, "FaCheckCircle", 0.6, 5.0, 0.75, C.accent1, "FFFFFF", "ok");
  text(s, [
    { text: "La solution est techniquement faisable. ", options: { bold: true } },
    { text: "Le pipeline est automatisé, paramétrable et rejouable : des fichiers RH (resynchronisés chaque nuit) et des activités Strava jusqu'au tableau de bord, avec notification Slack en temps réel." },
  ], { x: 1.6, y: 4.95, w: 11.1, h: 0.9, fontSize: 16, valign: "middle" });
  s.addNotes("Message principal : la solution est faisable et chiffrée. Le coût reste modéré (2,6 % de la masse salariale). " +
    "La prime n'est plus versée sur simple déclaration : les trajets Strava doivent couvrir au moins 50 % des jours ouvrés du mois (172 k€ sur déclaration, 122 k€ au prorata des mois conformes).");

  // 3 – Besoin
  s = contentSlide("Contexte", "Le besoin : récompenser la pratique sportive");
  const objs = [["FaFlask", "Tester la faisabilité", "Une chaîne complète, de la donnée brute au tableau de bord"],
    ["FaDatabase", "Identifier les données", "Données RH, activités de type Strava, distances domicile-bureau"],
    ["FaEuroSign", "Chiffrer l'impact", "Coût des avantages, nombre de bénéficiaires, jours accordés"]];
  for (let i = 0; i < objs.length; i++) {
    const y = 1.55 + i * 1.6;
    await iconCircle(s, objs[i][0], 0.6, y, 0.9, C.accent1, "FFFFFF", i);
    text(s, objs[i][1], { x: 1.75, y, w: 4.6, h: 0.45, fontSize: 20, bold: true, color: C.text2 });
    text(s, objs[i][2], { x: 1.75, y: y + 0.48, w: 4.6, h: 0.8, fontSize: 15, color: MUTED, valign: "top" });
  }
  card(s, 6.9, 1.55, 5.8, 2.2, C.background2, "prime");
  text(s, "Prime sportive · 5 % du salaire brut", { x: 7.15, y: 1.75, w: 5.3, h: 0.45, fontSize: 18, bold: true, color: C.accent2 });
  bullets(s, ["Trajet domicile-bureau déclaré à pied, à vélo, en trottinette…",
    "Distance cohérente : ≤ 15 km à pied, ≤ 25 km à vélo",
    "Trajets Strava sur ≥ 50 % des jours ouvrés du mois"], { x: 7.15, y: 2.3, w: 5.3, h: 1.3, fontSize: 14 });
  card(s, 6.9, 4.0, 5.8, 2.2, C.background2, "be");
  text(s, "5 journées bien-être", { x: 7.15, y: 4.2, w: 5.3, h: 0.45, fontSize: 18, bold: true, color: C.accent4 });
  bullets(s, ["Au moins 15 activités physiques sur 12 mois",
    "Chaque activité est publiée sur Slack pour créer de l'émulation"], { x: 7.15, y: 4.75, w: 5.3, h: 1.3 });
  s.addNotes("Les trois objectifs de la note de cadrage et les deux avantages, avec des paramètres non figés.");

  // 4 – Incohérences
  s = contentSlide("Contexte", "Incohérences relevées et hypothèses retenues");
  const head = (t) => ({ text: t, options: { bold: true, color: "FFFFFF", fill: { color: HEX.dk2 } } });
  const rows = [
    [head("Constat dans la demande"), head("Hypothèse retenue")],
    ["Prime « à chaque salarié sportif » (mail) vs « la majorité du temps », sur simple déclaration (note)",
      "Moyen déclaré sportif, distance cohérente ET trajets Strava ≥ 50 % des jours ouvrés (prorata mensuel)"],
    ["« Activité soutenue » (mail) vs « 15 activités par an » (note) ; les trajets comptent-ils ?",
      "Seuil paramétrable : 15 activités hors trajet sur 12 mois glissants"],
    ["Tableau d'exemple : « temps écoulé » ; métadonnées attendues : « date de fin »", "On stocke la date de fin, la durée est calculée"],
    ["Exemples incohérents : J. Mendes court sans sport déclaré ; 1,3 km en 1 h 56 ; « 46 min » pour 4 617 s",
      "Simulation fondée sur le sport déclaré, avec des vitesses réalistes"],
    ["Google Maps et Power BI imposés, mais « liberté sur les outils » (et un poste Linux)",
      "BAN + OSRM (Google interchangeable) ; Metabase"],
    ["Base de données « recommandée » pour les activités ; fichiers RH modifiés au fil de l'eau", "Strava → Redpanda direct (journal illimité) ; synchro RH chaque nuit, en ajout seul"],
  ];
  s.addTable(rows, { x: 0.6, y: 1.45, w: 12.1, colW: [6.6, 5.5], fontSize: 14, color: HEX.dk1, fontFace: "Calibri",
    border: { type: "solid", pt: 0.75, color: "C9D6D3" }, fill: { color: "FFFFFF" }, valign: "middle", rowH: 0.62,
    margin: [0.06, 0.1, 0.06, 0.1] });
  s.addNotes("Chaque ambiguïté a donné lieu à une hypothèse explicite et paramétrable, à valider avec Juliette.");

  // 5 – Données reçues
  s = contentSlide("Contexte", "Données reçues : 161 salariés, une qualité à fiabiliser");
  s.addChart(pres.charts.BAR, [{ name: "Salariés", labels: ["Véhicule", "Vélo / trottinette", "Transports en commun", "Marche / running"],
    values: [73, 54, 20, 14] }], { x: 0.6, y: 1.45, w: 6.2, h: 4.9, barDir: "bar", chartColors: [HEX.accent1],
    showTitle: true, title: "Moyen de déplacement déclaré (salariés)", titleFontSize: 15, titleColor: HEX.dk1,
    showValue: true, dataLabelPosition: "outEnd", showLegend: false, valGridLine: { style: "none" },
    catGridLine: { style: "none" }, valAxisHidden: true, catAxisOrientation: "maxMin", ...chartText });
  const issues = [["FaSpellCheck", "« Runing » × 18", "faute de frappe normalisée en « Course à pied »"],
    ["FaMapMarkedAlt", "19 adresses à vérifier", "sans numéro, sans code postal ou avec des abréviations tronquées"],
    ["FaExclamationTriangle", "3 codes postaux erronés", "ex. 34000 Frontignan au lieu de 34110"],
    ["FaUserSlash", "66 salariés sans sport", "95 sportifs déclarés, 15 sports différents"]];
  for (let i = 0; i < issues.length; i++) {
    const y = 1.55 + i * 1.2;
    await iconCircle(s, issues[i][0], 7.2, y, 0.75, i === 2 ? C.accent2 : C.accent4, "FFFFFF", i);
    text(s, issues[i][1], { x: 8.15, y: y - 0.02, w: 4.6, h: 0.4, fontSize: 17, bold: true, color: C.text2 });
    text(s, issues[i][2], { x: 8.15, y: y + 0.38, w: 4.6, h: 0.5, fontSize: 14, color: MUTED, valign: "top" });
  }
  s.addNotes("Le nettoyage est automatisé et testé (sportdata.rh.cleaning). Les anomalies d'adresse sont remontées par Soda en avertissement.");

  // =============================================================== SOLUTION
  pres.addSection({ title: "Solution" });
  // 6 – MCD
  s = contentSlide("Solution", "Modèle conceptuel de données");
  s.addImage({ path: A("mcd.png"), x: 0.75, y: 1.49, w: 11.85, h: 5.22, objectName: "MCD", altText: "MCD Merise" });
  s.addNotes("12 entités : le salarié est au centre, avec l'historique de ses versions (ajout seul) et son consentement Strava. L'activité porte l'indicateur de trajet domicile-travail ; elle vit dans Redpanda et Delta, pas dans une table SQL. En attendant Strava, une ligne du fichier de saisie RH publie une activité (SAISIE_ACTIVITE).");

  // 7 – Architecture
  s = contentSlide("Solution", "Architecture : un flux de bout en bout");
  s.addImage({ path: A("architecture_flux.png"), x: 1.35, y: 1.3, w: 10.65, h: 5.48, objectName: "Diagramme de flux",
    altText: "Diagramme de flux de données" });
  s.addNotes("Inspirée de l'exemple de la note. Les activités Strava (simulation, live ou API réelle) sont publiées directement dans Redpanda, qui les diffuse vers Slack et Spark ; " +
    "Delta Lake sur MinIO porte les couches bronze, silver et gold ; Metabase et Grafana assurent la restitution et le monitoring.");

  // 8 – Choix techniques
  s = contentSlide("Solution", "Un conteneur par brique, chacune justifiée");
  const t = [[head("Brique"), head("Rôle"), head("Pourquoi")],
    ["PostgreSQL 16", "RH (historisés), paramètres + entrepôt gold", "Rôles fins, historique en ajout seul, robuste"],
    ["Python", "Simulation Strava ou collecteur API (.env)", "Même format d'événement dans les deux modes"],
    ["Redpanda", "Journal des activités Strava (API Kafka)", "Rétention illimitée, rejouable, sans base intermédiaire"],
    ["Spark 3.5 + Delta", "Streaming bronze/silver, batch gold", "ACID, MERGE, time travel"],
    ["MinIO", "Stockage objet S3 du lakehouse", "Standard S3, transposable dans le cloud"],
    ["Soda Core", "Tests qualité intégrés au pipeline (YAML)", "Règles lisibles, versionnées, historisées"],
    ["Grafana", "Monitoring, alertes et logs des tests", "Lit le schéma monitoring, alerting intégré"],
    ["Metabase", "Tableau de bord KPI", "Équivalent Power BI sous Linux, provisionné par API"]];
  s.addTable(t, { x: 0.6, y: 1.45, w: 12.1, colW: [2.6, 4.6, 4.9], fontSize: 14, color: HEX.dk1, fontFace: "Calibri",
    border: { type: "solid", pt: 0.75, color: "C9D6D3" }, valign: "middle", rowH: 0.56, margin: [0.04, 0.1, 0.04, 0.1] });
  s.addNotes("Une brique par stack, conformément à la consigne. MinIO ne publie plus d'images Docker officielles : on utilise le fork communautaire pgsty/minio.");

  // 9 – Pipeline
  s = contentSlide("Solution", "Le pipeline en six étapes, chacune testée");
  const steps = [["FaFileExcel", "1. Init + synchro", "Un conteneur : migrations, RH + distances, topic, Metabase ; synchro RH chaque nuit à 4 h"],
    ["FaRunning", "2. Strava", "4 864 activités + 21 094 trajets (simulés) ou API réelle"],
    ["FaStream", "3. Redpanda", "Événements publiés directement, au même format, sans doublon"],
    ["FaLayerGroup", "4. Bronze → silver", "Spark Streaming, MERGE dédoublonné (Delta)"],
    ["FaCalculator", "5. Gold", "Règle des 50 % et prorata ; testé, puis publié en 1 transaction"],
    ["FaChartBar", "6. Restitution", "Metabase, Slack, Grafana : alertes avec les logs du test"]];
  for (let i = 0; i < steps.length; i++) {
    const col = i % 3, row = Math.floor(i / 3), x = 0.6 + col * 4.12, y = 1.5 + row * 2.65;
    card(s, x, y, 3.75, 2.3, C.background2, i);
    await iconCircle(s, steps[i][0], x + 0.25, y + 0.25, 0.75, row ? C.accent4 : C.accent1, "FFFFFF", i);
    text(s, steps[i][1], { x: x + 1.15, y: y + 0.3, w: 2.45, h: 0.65, fontSize: 18, bold: true, color: C.text2, valign: "middle" });
    text(s, steps[i][2], { x: x + 0.25, y: y + 1.15, w: 3.3, h: 1.0, fontSize: 14, color: MUTED, valign: "top" });
  }
  s.addNotes("Chaque étape est suivie de son test (principe du flow Kestra du projet 10) et le cycle s'arrête au premier échec. Statut, durée, volumétrie et logs sont écrits dans dwh.monitoring.");

  // 10 – Strava & Slack
  s = contentSlide("Solution", "Simulation Strava et messages Slack");
  bullets(s, ["4 864 activités sportives et 21 094 trajets domicile-travail (graine fixe, reproductible)",
    "Environ 90 % des activités dans le sport déclaré ; 25 % de sportifs occasionnels",
    "Vitesses et durées réalistes ; distance vide pour l'escalade, le judo…",
    "Métadonnées de la note + indicateur trajet_domicile_travail",
    "Seules les activités sportives récentes déclenchent un message : ni l'historique, ni les trajets"],
    { x: 0.6, y: 1.55, w: 5.9, h: 4.8, fontSize: 16 });
  const msgs = [["Bravo Juliette Mendes ! Tu viens de courir 10,8 km en 46 min ! Quelle énergie !", "09:42"],
    ["Magnifique Hugues Fischer ! Une randonnée de 19,9 km terminée et un nouveau spot à découvrir !", "09:49"],
    ["Au sommet Arthur Pendragon ! Belle séance d'escalade de 1 h 30 !", "18:05"]];
  text(s, "#sport-challenge", { x: 7.0, y: 1.5, w: 5.7, h: 0.4, fontSize: 16, bold: true, color: C.accent4 });
  for (let i = 0; i < msgs.length; i++) {
    const y = 2.05 + i * 1.5;
    card(s, 7.0, y, 5.7, 1.3, "FFFFFF", `msg${i}`);
    await iconCircle(s, "FaSlack", 7.2, y + 0.25, 0.6, C.accent2, "FFFFFF", `slack${i}`);
    text(s, [{ text: "sport-bot  ", options: { bold: true } }, { text: msgs[i][1], options: { color: MUTED, fontSize: 12 } }],
      { x: 8.0, y: y + 0.12, w: 4.5, h: 0.35, fontSize: 14 });
    text(s, msgs[i][0], { x: 8.0, y: y + 0.45, w: 4.55, h: 0.78, fontSize: 14, valign: "top" });
  }
  s.addNotes("Sans webhook, le notifier tourne en mode dry-run : le message est journalisé et tracé en base. Il suffit de renseigner SLACK_WEBHOOK_URL.");

  // 11 – Trajets
  s = contentSlide("Solution", "Contrôle des trajets : aucune déclaration incohérente");
  s.addChart(pres.charts.BAR, [
    { name: "Distance max constatée (km)", labels: ["Marche / running", "Vélo / trottinette"], values: [4.3, 18.6] },
    { name: "Seuil de la note (km)", labels: ["Marche / running", "Vélo / trottinette"], values: [15, 25] }],
  { x: 0.6, y: 1.45, w: 6.4, h: 4.9, barDir: "col", barGapWidthPct: 60, chartColors: [HEX.accent1, "C9D6D3"],
    showTitle: true, title: "Distance réelle d'itinéraire vs seuil", titleFontSize: 15, titleColor: HEX.dk1,
    showValue: true, dataLabelPosition: "outEnd", showLegend: true, legendPos: "b", legendFontSize: 12,
    valGridLine: { color: "E3ECEA", size: 0.5 }, catGridLine: { style: "none" }, valAxisMinVal: 0, ...chartText,
    dataLabelFormatCode: "0.0" });
  const tr = [["68", "trajets sportifs contrôlés (BAN + OSRM, piéton / vélo)"], ["0", "anomalie avec les seuils de 15 et 25 km"],
    ["6", "anomalies si le seuil vélo passait à 15 km"], ["13", "adresses géocodées avec un score faible, à vérifier par les RH"]];
  tr.forEach(([n, l], i) => {
    const y = 1.55 + i * 1.2;
    text(s, n, { x: 7.4, y, w: 1.3, h: 0.8, fontSize: 40, bold: true, color: i === 1 ? C.accent1 : C.accent2, valign: "middle" });
    text(s, l, { x: 8.75, y, w: 4.0, h: 0.8, fontSize: 15, valign: "middle" });
  });
  s.addNotes("La distance est calculée par itinéraire réel selon le mode (piéton, vélo), pas à vol d'oiseau. " +
    "Le fournisseur Google Maps est implémenté avec la même interface (DISTANCE_PROVIDER=google).");

  // 11 bis – Règle des 50 %
  s = contentSlide("Solution", "Trajets : la preuve par Strava, au prorata des mois");
  s.addChart(pres.charts.BAR, [
    { name: "Mois conforme (≥ 50 % des jours ouvrés)", labels: ["nov.", "déc.", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct."],
      values: [52, 57, 51, 55, 53, 52, 50, 48, 29, 29, 50, 54] },
    { name: "Non conforme", labels: ["nov.", "déc.", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct."],
      values: [16, 11, 17, 13, 15, 16, 18, 20, 39, 39, 18, 14] }],
  { x: 0.6, y: 1.45, w: 7.4, h: 4.9, barDir: "col", barGrouping: "stacked", chartColors: [HEX.accent1, "C9D6D3"],
    showTitle: true, title: "68 salariés au moyen sportif : conformité mensuelle", titleFontSize: 15, titleColor: HEX.dk1,
    showValue: false, showLegend: true, legendPos: "b", legendFontSize: 12, valGridLine: { color: "E3ECEA", size: 0.5 },
    catGridLine: { style: "none" }, ...chartText });
  bullets(s, ["Un mois est conforme si des trajets Strava (commute) couvrent ≥ 50 % des jours ouvrés (lun.–ven. hors fériés)",
    "Prime = 5 % × salaire × mois conformes / 12, sur les 12 derniers mois complets",
    "Les congés d'été se voient : 29 salariés conformes en juillet-août",
    "Saisie manuelle Strava jamais comptée ; trajets exclus du bien-être et de Slack",
    "Seuil paramétrable (taux_min_jours_trajet)"], { x: 8.3, y: 1.5, w: 4.4, h: 4.9, fontSize: 14 });
  s.addNotes("Strava devient le gage de confiance demandé : la déclaration RH ne suffit plus, il faut des trajets enregistrés la majorité du temps. " +
    "Le prorata est plus juste qu'un tout ou rien pour un mois de congés ou une embauche en cours d'année.");

  // 11 ter – Synchronisation RH et mise en production Strava
  s = contentSlide("Solution", "Exploitation : fichiers RH chaque nuit, Strava par le .env");
  card(s, 0.6, 1.5, 5.95, 4.85, C.background2, "sync");
  await iconCircle(s, "FaSync", 0.85, 1.75, 0.75, C.accent1, "FFFFFF", "sync");
  text(s, "Synchronisation RH à 4 h", { x: 1.8, y: 1.8, w: 4.6, h: 0.6, fontSize: 18, bold: true, color: C.text2, valign: "middle" });
  bullets(s, ["Les RH modifient les fichiers Excel ; sportdata-init les relit chaque nuit",
    "Ajout seul : une nouvelle version seulement si le contenu change (empreinte)",
    "Rien n'est supprimé : un salarié retiré reste en base, signalé, sans avantage",
    "Fichier invalide : rien n'est écrit, alerte ; le reste du pipeline continue",
    "« Synchro RH absente » : simple avertissement, non bloquant"], { x: 0.85, y: 2.6, w: 5.5, h: 3.6, fontSize: 14 });
  card(s, 6.75, 1.5, 5.95, 4.85, C.background2, "strava");
  await iconCircle(s, "FaStrava", 7.0, 1.75, 0.75, C.accent2, "FFFFFF", "strava");
  text(s, "Mise en production Strava", { x: 7.95, y: 1.8, w: 4.6, h: 0.6, fontSize: 18, bold: true, color: C.text2, valign: "middle" });
  bullets(s, ["Comme Slack : seul le .env change (STRAVA_CLIENT_ID / SECRET)",
    "Consentement OAuth de chaque salarié, une fois (RGPD), révocable",
    "Le collecteur publie le même événement : Spark, Slack, gold inchangés",
    "Données minimales : type, dates, distance, indicateur de trajet"], { x: 7.0, y: 2.6, w: 5.5, h: 3.6, fontSize: 14 });
  s.addNotes("Deux demandes d'exploitation : prendre en compte les déclarations des salariés saisies par les RH sans jamais perdre de données, " +
    "et permettre aux techniciens de passer en production en ne modifiant que le fichier .env.");

  // 12 – Qualité
  s = contentSlide("Solution", "Qualité : tests écrits d'abord, contrôles à chaque étape");
  s.addChart(pres.charts.BAR, [{ name: "Tests", labels: ["Unitaires", "Spark", "Intégration"], values: [399, 35, 10] }],
    { x: 0.6, y: 1.45, w: 5.6, h: 3.6, barDir: "bar", chartColors: [HEX.accent4], showTitle: true,
      title: "444 tests automatisés (TDD), tous verts", titleFontSize: 15, titleColor: HEX.dk1, showValue: true,
      dataLabelPosition: "outEnd", showLegend: false, valAxisHidden: true, valGridLine: { style: "none" },
      catGridLine: { style: "none" }, catAxisOrientation: "maxMin", ...chartText });
  text(s, "Tests écrits avant le code et rejoués à chaque build d'image : une régression bloque le déploiement.",
    { x: 0.6, y: 5.25, w: 5.6, h: 1.0, fontSize: 14, color: MUTED, valign: "top" });
  card(s, 6.7, 1.5, 6.0, 4.8, C.background2, "soda");
  text(s, [{ text: "38 contrôles Soda", options: { bold: true, color: HEX.dk2 } },
    { text: "  ·  en simulation : 37 exécutés, 36 OK · 1 avertissement", options: { color: MUTED } }], { x: 6.95, y: 1.7, w: 5.6, h: 0.5, fontSize: 18 });
  bullets(s, ["Activités (silver, Spark) : distance ≥ 0, fin > début, vitesse < 60 km/h, durée < 12 h, trajet avec distance",
    "Type connu, distance vide ⇔ sport sans distance ; salarié existant ; unicité ; fraîcheur (avec l'API Strava réelle)",
    "RH : salaire > 0, historique sans doublon, absents du fichier, géocodage douteux, repli à vol d'oiseau",
    "Gold (staging puis publié) : aucun nom, une ligne de KPI, coûts ≥ 0, prime < 50 % du salaire",
    "Exécutés comme étapes test_* du pipeline : un échec arrête le cycle et alerte Grafana"],
    { x: 6.95, y: 2.35, w: 5.5, h: 3.8, fontSize: 14 });
  s.addNotes("Les contraintes en base sont la première ligne de défense ; Soda et les contrôles métier valident chaque étape avant la suivante (write-audit-publish : un résultat non conforme n'est jamais publié).");

  // 13 – Monitoring
  s = contentSlide("Solution", "Monitoring : état, volumétrie et alertes");
  s.addImage({ path: A("grafana_top.png"), x: 0.6, y: 1.45, w: 8.3, h: 4.5, objectName: "Grafana", altText: "Tableau de bord Grafana" });
  bullets(s, ["Chaque étape et chaque test trace statut, durée, volumes et logs",
    "Volumétrie par couche : bronze, silver, gold",
    "5 alertes : test ou étape en échec, gold non publié, sauvegarde absente, synchro RH absente (avertissement)",
    "Un clic vers le diagnostic : logs et contrôles du test en échec",
    "Redpanda Console : retard des consommateurs (lag = 0)"], { x: 9.2, y: 1.5, w: 3.5, h: 4.8, fontSize: 15 });
  text(s, "Incident détecté pendant les tests : une transaction Soda restée ouverte bloquait le TRUNCATE du job gold. Corrigé par la fermeture des connexions, un lock_timeout et un timeout sur les transactions inactives.",
    { x: 0.6, y: 6.05, w: 8.3, h: 0.75, fontSize: 12, color: MUTED, italic: true, valign: "top" });
  s.addNotes("Le monitoring a permis de détecter un blocage réel (job gold « running » depuis 6 min), qui a été corrigé de façon durable.");

  // =============================================================== RÉSULTATS
  pres.addSection({ title: "Résultats" });
  // 14 – Metabase
  s = contentSlide("Résultats", "Restitution : le tableau de bord Metabase");
  s.addImage({ path: A("metabase_top.png"), x: 0.6, y: 1.45, w: 8.6, h: 4.54, objectName: "Metabase", altText: "Tableau de bord Metabase" });
  bullets(s, ["17 visuels : coûts, éligibles, jours, pratique, coût par BU, trajets conformes par mois, détail par salarié",
    "Source : schéma gold pseudonymisé (ID salarié, aucun nom), rôle bi_reader en lecture seule",
    "Provisionné par API à l'initialisation et exporté en JSON : reproductible",
    "Historique des indicateurs à chaque recalcul"], { x: 9.5, y: 1.5, w: 3.2, h: 5.0, fontSize: 14 });
  s.addNotes("Metabase est l'équivalent de Power BI autorisé par la consigne, et fonctionne sous Linux. L'export de définition est dans Livrable/.");

  // 15 – Impact financier
  s = contentSlide("Résultats", "Impact financier : 208 k€, dont près de 60 % de prime");
  const bus = ["Finance", "Marketing", "R&D", "Support", "Ventes"];
  s.addChart(pres.charts.BAR, [{ name: "Prime sportive", labels: bus, values: [41192, 22036, 5448, 34141, 19657] },
    { name: "Journées bien-être", labels: bus, values: [27135, 13403, 11846, 14028, 18782] }],
  { x: 0.6, y: 1.45, w: 7.6, h: 5.0, barDir: "col", barGrouping: "stacked", chartColors: [HEX.accent2, HEX.accent1],
    showTitle: true, title: "Coût annuel par BU (€)", titleFontSize: 15, titleColor: HEX.dk1, showValue: true,
    dataLabelPosition: "ctr", dataLabelColor: "FFFFFF", dataLabelFormatCode: "#,##0", showLegend: true, legendPos: "b",
    legendFontSize: 12, valGridLine: { color: "E3ECEA", size: 0.5 }, catGridLine: { style: "none" },
    valAxisLabelFormatCode: "#,##0", ...chartText, dataLabelColor: "FFFFFF" });
  const fin = [["122 474 €", "prime sportive (62 salariés, prorata)", C.accent2], ["85 194 €", "journées bien-être (73 salariés, 365 jours)", C.accent1],
    ["207 668 €", "coût total annuel", C.text2], ["2,56 %", "de la masse salariale (8,12 M€)", C.accent4]];
  fin.forEach(([n, l, col], i) => {
    const y = 1.55 + i * 1.22;
    text(s, n, { x: 8.6, y, w: 4.1, h: 0.6, fontSize: 30, bold: true, color: col });
    text(s, l, { x: 8.6, y: y + 0.58, w: 4.1, h: 0.45, fontSize: 14, color: MUTED });
  });
  s.addNotes("Finance est la BU la plus coûteuse : c'est la plus grande, avec beaucoup de cyclistes. Pour R&D, le coût vient surtout des jours bien-être. Sur simple déclaration, la prime aurait coûté 172 k€ : la preuve par Strava économise environ 50 k€.");

  // 16 – Paramètres & historique
  s = contentSlide("Résultats", "Paramètres modifiables, historique rejouable");
  const mech = [["FaSlidersH", "Paramètres en base", "param.parametre versionné par date d'effet : taux, seuils, nombre d'activités…"],
    ["FaSync", "Recalcul complet", "Changement détecté en 30 s : gold recalculé, testé puis publié, sans commande"],
    ["FaHistory", "Historique conservé", "gold.kpi_historique + time travel Delta, avec l'empreinte des paramètres"]];
  for (let i = 0; i < mech.length; i++) {
    const y = 1.55 + i * 1.55;
    await iconCircle(s, mech[i][0], 0.6, y, 0.8, C.accent1, "FFFFFF", i);
    text(s, mech[i][1], { x: 1.6, y, w: 4.4, h: 0.4, fontSize: 18, bold: true, color: C.text2 });
    text(s, mech[i][2], { x: 1.6, y: y + 0.42, w: 4.4, h: 0.9, fontSize: 14, color: MUTED, valign: "top" });
  }
  const sc = [[head("Scénario (vérifié)"), head("Anomalies"), head("Prime"), head("Total")],
    ["Paramètres de la note", "0", "122 474 €", "207 668 €"],
    ["Seuil vélo abaissé à 15 km", "6", "108 990 €", "194 184 €"],
    ["+ taux de prime à 4 %", "6", "87 192 €", "172 386 €"],
    ["Retour aux paramètres initiaux", "0", "122 474 €", "207 668 €"]];
  s.addTable(sc, { x: 6.4, y: 1.6, w: 6.3, colW: [2.8, 1.1, 1.2, 1.2], fontSize: 14, color: HEX.dk1, fontFace: "Calibri",
    border: { type: "solid", pt: 0.75, color: "C9D6D3" }, valign: "middle", rowH: 0.6, margin: [0.04, 0.08, 0.04, 0.08] });
  text(s, "Un INSERT dans param.parametre suffit : recalcul automatique en moins d'une minute. Un taux aberrant (0,9) est bloqué par test_gold_calcul et alerte Grafana.",
    { x: 6.4, y: 4.9, w: 6.3, h: 0.9, fontSize: 14, color: MUTED, italic: true, valign: "top" });
  s.addNotes("Répond à la demande de pouvoir relancer l'historique si une source ou un taux est modifié.");

  // 17 – Sécurité
  s = contentSlide("Résultats", "Sécurité des données RH");
  const sec = [["FaKey", "Secrets", ".env non versionné (chmod 600), modèle sans secret, sessions Metabase signées"],
    ["FaUserShield", "Moindre privilège", "Un rôle Postgres par usage ; BI en lecture seule ; historique RH non modifiable"],
    ["FaUserSecret", "Minimisation", "Lakehouse et BI : ID salarié seul, ni nom, ni adresse, ni GPS ; consentement Strava révocable"],
    ["FaNetworkWired", "Exposition réduite", "Ports liés à 127.0.0.1, réseau Docker interne, SCRAM-SHA-256"],
    ["FaGithub", "Dépôt", "Fichiers RH exclus du Git ; images figées par digest ; conteneurs sans root"],
    ["FaShieldAlt", "Robustesse", "Write-audit-publish, gold basculé en 1 transaction, sauvegarde testée"]];
  for (let i = 0; i < sec.length; i++) {
    const col = i % 3, row = Math.floor(i / 3), x = 0.6 + col * 4.12, y = 1.5 + row * 2.6;
    card(s, x, y, 3.75, 2.25, C.background2, i);
    await iconCircle(s, sec[i][0], x + 0.25, y + 0.25, 0.7, C.accent4, "FFFFFF", i);
    text(s, sec[i][1], { x: x + 1.1, y: y + 0.3, w: 2.5, h: 0.6, fontSize: 18, bold: true, color: C.text2, valign: "middle" });
    text(s, sec[i][2], { x: x + 0.25, y: y + 1.1, w: 3.3, h: 1.0, fontSize: 14, color: MUTED, valign: "top" });
  }
  s.addNotes("À prévoir en production : TLS partout, un coffre de secrets, des comptes MinIO par service, la pseudonymisation dans le BI, une politique de rétention RGPD.");

  // =============================================================== CONCLUSION
  pres.addSection({ title: "Conclusion" });
  // 18 – Démo
  s = contentSlide("Conclusion", "Démonstration live");
  const demo = [["compose up -d", "Démarrage : chaque étape d'init est testée"],
    ["Redpanda Console", "Topic strava.activites, retard des consommateurs"], ["Mode démo", "Une activité toutes les 1 à 3 min → message Slack en < 1 s"],
    ["Metabase", "KPI : coûts, éligibles, pratique sportive"], ["INSERT d'un paramètre", "Recalcul automatique, testé puis publié"],
    ["Grafana", "Étapes, tests, alertes et logs"]];
  demo.forEach(([a, b], i) => {
    const x = 0.6 + i * 2.05;
    s.addShape(pres.shapes.OVAL, { x: x + 0.55, y: 1.7, w: 0.8, h: 0.8, fill: { color: i % 2 ? HEX.accent4 : HEX.accent1 },
      line: { type: "none" }, objectName: `étape ${i}` });
    text(s, String(i + 1), { x: x + 0.55, y: 1.7, w: 0.8, h: 0.8, fontSize: 24, bold: true, color: "FFFFFF", align: "center", valign: "middle" });
    if (i < demo.length - 1) s.addShape(pres.shapes.LINE, { x: x + 1.45, y: 2.1, w: 1.25, h: 0, line: { color: "C9D6D3", width: 2 },
      objectName: `liaison ${i}` });
    text(s, a, { x, y: 2.75, w: 1.9, h: 0.8, fontSize: 15, bold: true, color: C.text2, align: "center", valign: "top" });
    text(s, b, { x, y: 3.6, w: 1.9, h: 1.2, fontSize: 14, color: MUTED, align: "center", valign: "top" });
  });
  card(s, 0.6, 5.2, 12.1, 1.2, C.background2, "urls");
  text(s, "Metabase\u00A0localhost:3001  ·  Grafana\u00A0localhost:3000  ·  Redpanda Console\u00A0localhost:8080  ·  MinIO\u00A0localhost:9001  ·  Adminer\u00A0localhost:8082  ·  Spark UI\u00A0localhost:4040",
    { x: 0.85, y: 5.2, w: 11.6, h: 1.2, fontSize: 15, color: C.text2, valign: "middle" });
  s.addNotes("Prévoir environ 8 minutes. Lancer docker compose up -d avant la soutenance, puis le mode démo (docker compose --profile demo up -d demo) ; l'arrêter à la fin (docker compose --profile demo stop demo) ; garder une requête INSERT prête (dans Adminer) pour montrer le recalcul automatique.");

  // 19 – Suites
  s = pres.addSlide({ masterName: "CONCLUSION", sectionTitle: "Conclusion" });
  s.addText("Limites et prochaines étapes", { placeholder: "title" });
  text(s, "Limites du POC", { x: 0.6, y: 1.55, w: 5.8, h: 0.5, fontSize: 20, bold: true, color: "F4A261" });
  s.addText(["Activités simulées tant que l'API Strava n'est pas branchée",
    "Congés non déduits des jours ouvrés (dates absentes des fichiers RH)",
    "Alertes Grafana sans canal d'envoi (webhook Slack à brancher)",
    "Plateforme mono-nœud, Redpanda en mode dev, comptes MinIO non séparés"].map((t2, i, arr) =>
    ({ text: t2, options: { bullet: true, breakLine: i < arr.length - 1 } })),
  { isTextBox: true, x: 0.6, y: 2.15, w: 5.8, h: 3.4, fontSize: 16, color: "FFFFFF", paraSpaceAfter: 10, valign: "top", margin: 0 });
  text(s, "Prochaines étapes", { x: 7.0, y: 1.55, w: 5.7, h: 0.5, fontSize: 20, bold: true, color: "8AD1C2" });
  s.addText(["Renseigner les identifiants Strava dans le .env et recueillir les consentements",
    "Valider les hypothèses (CDD, coût d'un jour) avec Juliette et les RH",
    "Faire vérifier les 13 adresses mal géocodées",
    "Pilote de 3 mois puis industrialisation (cloud, TLS, coffre de secrets)"].map((t2, i, arr) =>
    ({ text: t2, options: { bullet: true, breakLine: i < arr.length - 1 } })),
  { isTextBox: true, x: 7.0, y: 2.15, w: 5.7, h: 3.4, fontSize: 16, color: "FFFFFF", paraSpaceAfter: 10, valign: "top", margin: 0 });
  await iconCircle(s, "FaFlagCheckered", 0.6, 5.85, 0.8, C.accent2, "FFFFFF", "go");
  text(s, "Décision proposée : lancer un pilote de 3 mois avec une connexion Strava réelle (budget annuel estimé ≈ 208 k€)",
    { x: 1.6, y: 5.85, w: 11.1, h: 0.8, fontSize: 17, bold: true, color: "FFFFFF", valign: "middle" });
  s.addNotes("Conclure sur la décision attendue et ouvrir les questions.");

  const file = path.join(OUT, "Presentation_POC_Avantages_Sportifs.pptx");
  await pres.writeFile({ fileName: file });
  await applyTheme(file, THEME);
  console.log("écrit :", file);
})().catch((e) => { console.error(e); process.exit(1); });
