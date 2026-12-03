package sh.boulderme.core

/**
 * Models the site's own work uses, as the apps credit them at the bottom of Settings after the hold model's datasets
 * (HoldModel.CREDITS), and the README's Credits: each a name, who made it, its licence and where it is.
 */
object Credits {
    val MODELS: List<List<String>> = listOf(
        listOf("SAM 3D Body", "Meta", "SAM License", "https://github.com/facebookresearch/sam-3d-body"),
    )
    const val MODELS_NOTE = "A climber's body acting out a go on the rock, as its video plays, is worked out with this model."
}
