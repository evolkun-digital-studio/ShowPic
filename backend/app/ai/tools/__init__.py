from .base import MAX_REFS_TOTAL as MAX_REFS_TOTAL
from .base import ReferenceOut as ReferenceOut
from .base import ShootIn as ShootIn
from .generation import Angle, Dress, Flatlay, Model, Pose, ScenarioShoot, Scene, TryOn
from .processing import Background, Colour, Enhance

registry = {
    cls.name: cls
    for cls in (TryOn, Dress, Pose, Model, Angle, Scene, Colour, Background, Enhance, Flatlay, ScenarioShoot)
}
