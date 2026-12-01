"""Small validated local illustrations; no model-generated coordinates required."""
import math

from .protocol import Scene, parse_scene

NAMES = ('rain', 'water_cycle', 'cat', 'house', 'tree', 'flower', 'fish', 'sun')


def visual_declaration():
    return {'name': 'show_visual', 'behavior': 'NON_BLOCKING',
            'description': 'Quick local animation or simple drawing. Prefer for rain, water cycle, cat, house, tree, flower, fish or sun. Speech can continue while it draws.',
            'parameters': {'type': 'OBJECT', 'properties': {
                'name': {'type': 'STRING', 'enum': list(NAMES)}}, 'required': ['name']}}


def local_visual(args):
    if not isinstance(args, dict) or set(args) != {'name'} or args['name'] not in NAMES:
        return Scene(rejected=['unknown local illustration'])
    name, commands = args['name'], []

    def add(kind, **fields):
        commands.append({'primitive': kind, 'id': f'p{len(commands)}', 'color': 'ink', 'width': 4, **fields})

    def path(points, closed=False):
        add('draw_path', points=points, closed=closed,
            start_ms=len(commands)*600, duration_ms=550)

    def circle(x, y, radius):
        add('draw_circle', x=x, y=y, radius=radius, start_ms=len(commands)*600)

    if name in ('rain', 'water_cycle'):
        for x, y in ((280, 135), (320, 115), (360, 135)):
            add('draw_circle', x=x, y=y, radius=40, fill=True, color='green')
        add('draw_rectangle', x=180, y=380, w=280, h=12, fill=True, color='green')
        for cycle in range(3):
            for index, x in enumerate((280, 320, 360)):
                start = cycle*1800+index*250
                identifier = f'p{len(commands)}'
                add('draw_circle', x=x, y=190, radius=4, start_ms=start, color='amber', fill=True)
                # Transforms have no drawing style fields.
                commands.append({'primitive': 'translate_object', 'id': identifier,
                                 'move_y': 175, 'start_ms': start, 'duration_ms': 1500})
        if name == 'water_cycle':
            add('draw_circle', x=160, y=115, radius=25, color='amber')
            add('draw_arrow', points=[[200, 340], [200, 220]], color='amber')
    elif name == 'house':
        path([[220, 350], [220, 230], [420, 230], [420, 350], [220, 350]])
        path([[200, 230], [320, 130], [440, 230]], True)
        path([[295, 350], [295, 280], [345, 280], [345, 350]])
        path([[365, 260], [395, 260], [395, 290], [365, 290]], True)
    elif name == 'cat':
        path([[220, 220], [220, 140], [275, 180], [365, 180], [420, 140],
              [420, 220], [410, 300], [370, 335], [270, 335], [230, 300], [220, 220]])
        circle(275, 245, 7)
        circle(365, 245, 7)
        path([[310, 275], [330, 275], [320, 287]], True)
        path([[290, 300], [305, 310], [320, 295], [335, 310], [350, 300]])
        path([[260, 280], [205, 270]])
        path([[380, 280], [435, 270]])
    elif name == 'tree':
        path([[295, 370], [295, 260], [345, 260], [345, 370]])
        path([[210, 270], [250, 210], [230, 210], [280, 150], [265, 150],
              [320, 90], [375, 150], [360, 150], [410, 210], [390, 210], [430, 270]], True)
    elif name == 'fish':
        path([[220, 250], [260, 200], [340, 200], [390, 250], [340, 300],
              [260, 300], [220, 250]])
        path([[390, 250], [445, 200], [445, 300]], True)
        circle(260, 240, 6)
    elif name == 'flower':
        for x, y in ((320, 170), (365, 205), (350, 255), (290, 255), (275, 205)):
            circle(x, y, 30)
        circle(320, 215, 23)
        path([[320, 285], [320, 380]])
        path([[320, 340], [365, 310], [350, 350], [320, 355]])
    elif name == 'sun':
        circle(320, 240, 65)
        for index in range(8):
            angle = index*math.tau/8
            path([[320+radius*math.cos(angle), 240+radius*math.sin(angle)] for radius in (85, 115)])
    return parse_scene({'render': commands})
