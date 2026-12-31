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
    ("floor", "paint-bucket", N_("Piso"), N_("Escolha um piso e clique nos cômodos.")),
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
    ("low", N_("Mureta"), N_("Baixa: o sinal passa por cima.")),
    ("rail", N_("Guarda-corpo"), N_("Uma grade ou um vidro baixo: não segura o sinal.")),
    ("open", N_("Só uma divisa"), N_("Não há parede: a linha separa dois cômodos abertos.")),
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
    "folding": N_("Sanfonada"), "gap": N_("Vão sem porta"), "garage": N_("Portão de garagem"),
    "window": N_("Janela"), "wide_window": N_("Porta de vidro"),
}  # fmt: skip
DEVICES = {
    "router": N_("Roteador"), "repeater": N_("Repetidor ou mesh"),
    "socket": N_("Tomada de rede"), "computer": N_("Computador fixo"),
}  # fmt: skip
THINGS = {
    "sofa": N_("Sofá"), "corner_sofa": N_("Sofá de canto"), "armchair": N_("Poltrona"),
    "coffee_table": N_("Mesa de centro"), "tv": N_("TV com rack"), "bookcase": N_("Estante"),
    "rug": N_("Tapete"), "piano": N_("Piano"), "fireplace": N_("Lareira"),
    "lamp": N_("Luminária"), "plant": N_("Planta em vaso"), "aquarium": N_("Aquário"),
    "mirror": N_("Espelho grande"),
    "bed": N_("Cama de casal"), "king_bed": N_("Cama king"), "single_bed": N_("Cama de solteiro"),
    "bunk_bed": N_("Beliche"), "crib": N_("Berço"), "nightstand": N_("Criado-mudo"),
    "wardrobe": N_("Armário"), "dresser": N_("Cômoda"), "vanity": N_("Penteadeira"),
    "stove": N_("Fogão"), "fridge": N_("Geladeira"), "sink": N_("Pia"),
    "counter": N_("Bancada"), "island": N_("Ilha de cozinha"), "cupboard": N_("Armário de cozinha"),
    "dishwasher": N_("Lava-louças"), "microwave": N_("Micro-ondas"),
    "dining": N_("Mesa com 6 cadeiras"), "table": N_("Mesa"),
    "round_table": N_("Mesa redonda com cadeiras"), "chair": N_("Cadeira"),
    "stool": N_("Banqueta"),
    "toilet": N_("Vaso"), "bidet": N_("Bidê"), "washbasin": N_("Lavatório"),
    "shower": N_("Chuveiro"), "bathtub": N_("Banheira"),
    "washer": N_("Máquina de lavar"), "dryer": N_("Secadora"), "laundry_sink": N_("Tanque"),
    "clothesline": N_("Varal"), "water_heater": N_("Boiler"), "ironing": N_("Tábua de passar"),
    "desk": N_("Escrivaninha"), "corner_desk": N_("Escrivaninha em L"),
    "office_chair": N_("Cadeira de escritório"), "printer": N_("Impressora"),
    "cabinet": N_("Arquivo"), "treadmill": N_("Esteira"), "bike": N_("Bicicleta ergométrica"),
    "pool_table": N_("Mesa de sinuca"), "pet_bed": N_("Cama do pet"),
    "car": N_("Carro"), "motorcycle": N_("Moto"), "bicycle": N_("Bicicleta"),
    "pool": N_("Piscina"), "grill": N_("Churrasqueira"), "tree": N_("Árvore"),
    "bush": N_("Arbusto"), "bench": N_("Banco"), "lounger": N_("Espreguiçadeira"),
    "hammock": N_("Rede"), "parasol": N_("Guarda-sol"), "doghouse": N_("Casinha de cachorro"),
    "stairs": N_("Escada"), "spiral_stairs": N_("Escada caracol"), "elevator": N_("Elevador"),
    "column": N_("Pilar"), "box": N_("Outro"),
}  # fmt: skip
GROUPS = {
    "living": N_("Sala"), "bedroom": N_("Quarto"), "kitchen": N_("Cozinha"),
    "bathroom": N_("Banheiro"), "laundry": N_("Área de serviço"),
    "office": N_("Escritório e lazer"), "outside": N_("Lado de fora"),
    "more": N_("Escadas e outros"),
}  # fmt: skip
TONES = {
    "": N_("Cor de sempre"), "wood": N_("Madeira clara"), "dark": N_("Madeira escura"),
    "white": N_("Branco"), "gray": N_("Cinza"), "black": N_("Preto"), "beige": N_("Bege"),
    "red": N_("Vermelho"), "orange": N_("Laranja"), "yellow": N_("Amarelo"),
    "green": N_("Verde"), "blue": N_("Azul"), "purple": N_("Roxo"), "pink": N_("Rosa"),
}  # fmt: skip
FINISHES = {
    "": N_("Sem piso"), "wood": N_("Madeira"), "herringbone": N_("Taco"),
    "tile": N_("Porcelanato"), "small_tile": N_("Azulejo"), "checker": N_("Xadrez"),
    "marble": N_("Mármore"), "stone": N_("Pedra"), "concrete": N_("Cimento"),
    "carpet": N_("Carpete"), "deck": N_("Deque"), "grass": N_("Grama"),
}  # fmt: skip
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
    if opening.kind in ("window", "wide_window", "gap", "garage"):
        return tr(OPENINGS[opening.kind])
    return tr("Porta")


__all__ = [
    "DEVICES", "FINISHES", "GLASS", "GROUPS", "LEAVES", "MATERIALS", "MEASURES", "MEASURE_HELP",
    "OPENINGS", "SLABS", "THINGS", "TONES", "TOOLS", "floor_name", "opening_name", "wall_between",
]  # fmt: skip
