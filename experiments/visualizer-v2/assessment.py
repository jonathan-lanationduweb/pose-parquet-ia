"""Hand-authored observations after inspecting the 15 pairs and contact crops.
Scores are an agent's visual assessment, never a simulated human verdict.
"""
import json
from pathlib import Path

OUT=Path(__file__).resolve().parents[2]/"review/visualizer-v2-benchmark"
scenes={
    "bureau-vide":dict(current=[4,3,3,None,3,None,3,3],new=[4,3,3,None,4,None,3,3],note="Perspective et échelle visuellement comparables. V2 apaise le contraste et la dominante orange. Il garde les répétitions de la texture et une intégration encore plate près de certaines plinthes."),
    "thin-legs":dict(current=[4,3,3,3,3,None,3,2],new=[4,3,3,3,3,None,3,2],note="V2 évite les plages lumineuses très dures de CURRENT, mais les contacts perdent de la profondeur. Les pieds sont conservés ; le crop 200 % montre toujours un collier de photo d'origine autour de certains pieds."),
    "chambre":dict(current=[4,3,3,None,4,None,3,3],new=[4,3,3,None,3,None,3,3],note="Projection comparable. V2 garde l'orientation lumineuse globale mais atténue trop la découpe du soleil près de la baie. CURRENT conserve davantage de structure lumineuse."),
    "petite-piece":dict(current=[3,3,3,3,3,None,3,3],new=[3,3,3,3,3,None,3,3],note="V2 est plus clair sous le bureau et moins gris ; le contact du mobilier paraît moins ancré. Le masque et les restes de photo sous le radiateur limitent les deux moteurs."),
    "premibel-entree":dict(current=[4,3,3,3,3,None,3,3],new=[4,3,3,3,4,None,3,3],note="V2 donne un bois plus calme et moins surexposé. La plante, le tapis et le meuble restent présents. Franges et bord du tapis demeurent imparfaits, et la source 800×916 limite le zoom."),
}
criteria=["perspective","scale","floor boundary","occlusions","lighting","finish","material","transitions"]
rows=[]
for scene,assessment in scenes.items():
    for product in ["CHENF36014","BTRPF39009","POINF36005"]:
        rows.append(dict(scene=scene,product=product,reviewer="Codex visual inspection; not human review",humanReviewPending=True,observation=assessment["note"],CURRENT={f"S{i+1}":dict(criterion=name,score=score) for i,(name,score) in enumerate(zip(criteria,assessment["current"]))},NEW={f"S{i+1}":dict(criterion=name,score=score) for i,(name,score) in enumerate(zip(criteria,assessment["new"]))}))
(OUT/"visual-assessment.json").write_text(json.dumps(dict(scale="1 poor → 5 convincing; null = not evaluable. Physical scale and finish not certified.",verdict="VISUALIZER_V2_PROMISING",status="Provisional agent visual assessment; human validation pending",pairs=rows),ensure_ascii=False,indent=2),encoding="utf-8")
print("Saved 15 visual assessments; human rubric remains unfilled")
