"""What people call each thing of a plan, and what each tool does."""

from __future__ import annotations

from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Opening, Wall
from ispbench.homemap import floor_name
from ispbench.i18n import N_, tr

TOOLS = (
    ("select", "mouse-pointer-2", N_("Selecionar"),
     N_("Clique para escolher, arraste para mover. Shift soma, e um retângulo pega o que estiver "
        "dentro.")),
    ("hand", "hand", N_("Mão"),
     N_("Arraste para andar pelo desenho. Em qualquer ferramenta, a barra de espaço faz o "
        "mesmo.")),
    ("wall", "pen-line", N_("Parede"),
     N_("Clique nos cantos, um depois do outro. Para uma medida exata, aponte a direção, digite "
        "e tecle Enter. Esc termina.")),
    ("room", "vector-square", N_("Cômodo"),
     N_("Arraste de um canto ao outro. Ou clique num canto e digite a largura, Tab e a "
        "altura.")),
    ("door", "door-open", N_("Porta"),
     N_("Clique na parede. Ela abre para o lado em que o ponteiro está.")),
    ("window", "grid-2x2", N_("Janela"), N_("Clique na parede.")),
    ("ruler", "ruler", N_("Trena"),
     N_("Clique em dois lugares para ver a distância. Com Shift, a medida fica no desenho.")),
    ("device", "router", N_("Aparelho"), N_("Clique onde ele fica.")),
    ("text", "type", N_("Texto"),
     N_("Clique num cômodo para dar o nome dele, ou fora para deixar uma anotação.")),
    ("thing", "sofa", N_("Móvel"),
     N_("Clique onde ele fica. Perto de uma parede, ele encosta nela; G gira.")),
)  # fmt: skip

MATERIALS = (
    ("", N_("Não sei"), N_("Conta como uma parede de tijolo.")),
    ("drywall", N_("Drywall ou gesso"), N_("Deixa passar boa parte do sinal.")),
    ("wood", N_("Madeira"), N_("Deixa passar quase todo o sinal.")),
    ("glass", N_("Vidro"), N_("Deixa passar quase todo o sinal.")),
    ("brick", N_("Tijolo"), N_("Segura bem o sinal de 5 GHz.")),
    ("brick2", N_("Tijolo grosso (24 cm)"), N_("Segura muito o sinal.")),
    ("block", N_("Bloco de concreto"), N_("Segura bem o sinal de 5 GHz.")),
    ("concrete", N_("Concreto"), N_("Segura muito o sinal.")),
    ("concrete2", N_("Concreto grosso (20 cm)"), N_("Quase nada passa.")),
    ("reinforced", N_("Concreto armado"), N_("Quase nada passa.")),
    ("metal", N_("Metal"), N_("Quase nada passa.")),
)
LEAVES = (
    ("", N_("Fica aberta, ou não sei")), ("wood", N_("Madeira, fica fechada")),
    ("glass", N_("Vidro, fica fechada")), ("metal", N_("Metal, fica fechada")),
)  # fmt: skip
GLASS = (
    ("", N_("Vidro comum")), ("low_e", N_("Vidro metalizado (economiza energia)")),
    ("metal", N_("Com tela ou grade de metal")),
)  # fmt: skip
OPENINGS = {
    "door": N_("Simples"), "double": N_("Dupla"), "sliding": N_("De correr"),
    "folding": N_("Sanfonada"), "gap": N_("Vão sem porta"), "window": N_("Janela"),
}  # fmt: skip
DEVICES = {
    "router": N_("Roteador"), "repeater": N_("Repetidor ou mesh"),
    "socket": N_("Tomada de rede"), "computer": N_("Computador fixo"),
}  # fmt: skip
THINGS = {
    "bed": N_("Cama de casal"), "single_bed": N_("Cama de solteiro"), "sofa": N_("Sofá"),
    "table": N_("Mesa"), "desk": N_("Escrivaninha"), "wardrobe": N_("Armário"),
    "stove": N_("Fogão"), "sink": N_("Pia"), "toilet": N_("Vaso"), "shower": N_("Chuveiro"),
    "stairs": N_("Escada"), "fridge": N_("Geladeira"), "mirror": N_("Espelho grande"),
    "aquarium": N_("Aquário"), "box": N_("Outro"),
}  # fmt: skip
IN_THE_WAY = frozenset({"fridge", "mirror", "aquarium"})
SLABS = (("concrete", N_("Concreto")), ("wood", N_("Madeira")), ("", N_("Não sei")))
MEASURES = (("inside", N_("Por dentro")), ("axis", N_("Pelo meio")), ("outside", N_("Por fora")))
MEASURE_HELP = {
    "inside": N_("De face a face, como a trena mede dentro do cômodo."),
    "axis": N_("De meio a meio das paredes."),
    "outside": N_("Com a espessura das paredes das pontas."),
}


def wall_between(floor: Floor, wall: Wall) -> str:
    """``Entre a Sala e o Quarto``: the only way to tell one wall from the next in words."""
    faces = shapes.shape(floor).faces
    sides = []
    for face in faces:
        if wall.id in face.walls:
            room = next((r for r in floor.rooms if face.has(r.inside)), None)
            sides.append(room.name if room is not None else tr("um cômodo sem nome"))
    if len(sides) >= 2:
        return tr("Entre {a} e {b}").format(a=sides[0], b=sides[1])
    if sides:
        return tr("Entre {a} e o lado de fora").format(a=sides[0])
    return tr("Não fecha nenhum cômodo")


def opening_name(opening: Opening) -> str:
    if opening.is_window:
        return tr("Janela")
    if opening.kind == "gap":
        return tr("Vão sem porta")
    return tr("Porta")


__all__ = [
    "DEVICES", "GLASS", "IN_THE_WAY", "LEAVES", "MATERIALS", "MEASURES", "MEASURE_HELP",
    "OPENINGS", "SLABS", "THINGS", "TOOLS", "floor_name", "opening_name", "wall_between",
]  # fmt: skip
