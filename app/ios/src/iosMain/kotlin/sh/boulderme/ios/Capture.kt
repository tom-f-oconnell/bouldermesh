package sh.boulderme.ios

import platform.UIKit.UINavigationController

import kotlinx.cinterop.CValue
import kotlinx.cinterop.cValue
import kotlinx.cinterop.get
import kotlinx.cinterop.readBytes
import kotlinx.cinterop.reinterpret
import kotlinx.cinterop.useContents
import kotlinx.cinterop.usePinned
import kotlinx.cinterop.addressOf
import kotlinx.cinterop.value
import kotlinx.cinterop.ObjCAction
import kotlinx.cinterop.memScoped
import kotlinx.cinterop.alloc
import kotlinx.cinterop.ptr
import kotlinx.cinterop.toKString
import platform.ARKit.ARCamera
import platform.ARKit.ARFrame
import platform.ARKit.ARPlaneDetectionHorizontal
import platform.ARKit.ARPlaneDetectionVertical
import platform.ARKit.ARRaycastResult
import platform.ARKit.ARRaycastTarget
import platform.ARKit.ARRaycastTargetAlignment
import platform.ARKit.ARSCNView
import platform.ARKit.ARSceneReconstructionMesh
import platform.ARKit.ARTrackingState
import platform.ARKit.ARWorldTrackingConfiguration
import platform.AVFoundation.AVCaptureDevice
import platform.AVFoundation.AVCaptureWhiteBalanceModeLocked
import platform.AVFoundation.AVMediaTypeVideo
import platform.AVFoundation.isWhiteBalanceModeSupported
import platform.AVFoundation.setWhiteBalanceMode
import platform.AVFoundation.authorizationStatusForMediaType
import platform.AVFoundation.setActiveMaxExposureDuration
import platform.AVFoundation.setExposureTargetBias
import platform.AVFoundation.minExposureTargetBias
import platform.AVFoundation.maxExposureTargetBias
import platform.CoreFoundation.CFDictionaryRef
import platform.CoreFoundation.CFRelease
import platform.CoreFoundation.CFRetain
import platform.CoreFoundation.CFStringCreateWithCString
import platform.CoreFoundation.CFStringRef
import platform.CoreFoundation.CFURLRef
import platform.CoreFoundation.kCFStringEncodingUTF8
import platform.CoreGraphics.CGAffineTransformMakeRotation
import platform.CoreGraphics.CGImageRelease
import platform.CoreGraphics.CGPointMake
import platform.CoreGraphics.CGRectMake
import platform.QuartzCore.CAShapeLayer
import platform.UIKit.UIBezierPath
import sh.boulderme.core.LapMap
import sh.boulderme.core.ShotCameras
import platform.CoreImage.CIContext
import platform.CoreImage.CIImage
import platform.CoreImage.createCGImage
import platform.CoreMedia.CMTimeMake
import platform.CoreVideo.CVPixelBufferGetBaseAddressOfPlane
import platform.CoreVideo.CVPixelBufferGetBytesPerRowOfPlane
import platform.CoreVideo.CVPixelBufferGetHeightOfPlane
import platform.CoreVideo.CVPixelBufferGetPlaneCount
import platform.CoreVideo.CVPixelBufferGetWidthOfPlane
import platform.CoreVideo.CVPixelBufferLockBaseAddress
import platform.CoreVideo.CVPixelBufferRef
import platform.CoreVideo.CVPixelBufferUnlockBaseAddress
import platform.CoreVideo.kCVPixelBufferLock_ReadOnly
import platform.Foundation.CFBridgingRelease
import platform.Foundation.CFBridgingRetain
import platform.Foundation.NSData
import platform.Foundation.NSDate
import platform.Foundation.NSDateFormatter
import platform.Foundation.NSDictionary
import platform.Foundation.NSLocale
import platform.Foundation.NSNumber
import platform.Foundation.dictionaryWithDictionary
import platform.Foundation.numberWithDouble
import platform.Foundation.numberWithInt
import platform.Foundation.NSSelectorFromString
import platform.Foundation.NSTimer
import platform.Foundation.NSURL
import platform.Foundation.dataWithBytes
import platform.Foundation.dateWithTimeIntervalSince1970
import platform.Foundation.timeIntervalSince1970
import platform.ImageIO.CGImageDestinationAddImage
import platform.ImageIO.CGImageDestinationCreateWithURL
import platform.ImageIO.CGImageDestinationFinalize
import platform.ImageIO.kCGImageDestinationLossyCompressionQuality
import platform.ImageIO.kCGImagePropertyExifDateTimeOriginal
import platform.ImageIO.kCGImagePropertyExifDictionary
import platform.ImageIO.kCGImagePropertyExifExposureTime
import platform.ImageIO.kCGImagePropertyExifFocalLenIn35mmFilm
import platform.ImageIO.kCGImagePropertyExifUserComment
import platform.ImageIO.kCGImagePropertyGPSAltitude
import platform.ImageIO.kCGImagePropertyGPSAltitudeRef
import platform.ImageIO.kCGImagePropertyGPSDictionary
import platform.ImageIO.kCGImagePropertyGPSHPositioningError
import platform.ImageIO.kCGImagePropertyGPSImgDirection
import platform.ImageIO.kCGImagePropertyGPSImgDirectionRef
import platform.ImageIO.kCGImagePropertyGPSLatitude
import platform.ImageIO.kCGImagePropertyGPSLatitudeRef
import platform.ImageIO.kCGImagePropertyGPSLongitude
import platform.ImageIO.kCGImagePropertyGPSLongitudeRef
import platform.ImageIO.kCGImagePropertyOrientation
import platform.ImageIO.kCGImagePropertyTIFFDictionary
import platform.ImageIO.kCGImagePropertyTIFFMake
import platform.ImageIO.kCGImagePropertyTIFFModel
import platform.ImageIO.kCGImagePropertyTIFFSoftware
import platform.SceneKit.SCNBillboardConstraint
import platform.SceneKit.SCNBox
import platform.SceneKit.SCNGeometry
import platform.SceneKit.SCNGeometryElement
import platform.SceneKit.SCNGeometryPrimitiveTypeTriangles
import platform.SceneKit.SCNGeometrySource
import platform.SceneKit.SCNGeometrySourceSemanticColor
import platform.SceneKit.SCNGeometrySourceSemanticVertex
import platform.SceneKit.SCNLightingModelConstant
import platform.SceneKit.SCNMaterial
import platform.SceneKit.SCNSphere
import platform.SceneKit.SCNMatrix4
import platform.SceneKit.SCNNode
import platform.SceneKit.SCNScene
import platform.SceneKit.SCNTorus
import platform.SceneKit.SCNVector3Make
import platform.UIKit.NSLayoutConstraint
import platform.UIKit.UIColor
import platform.UIKit.UIDevice
import platform.UIKit.UILabel
import platform.UIKit.UILayoutConstraintAxisVertical
import platform.UIKit.UIProgressView
import platform.UIKit.UIProgressViewStyle
import platform.UIKit.UIStackView
import platform.UIKit.UIGestureRecognizerStateCancelled
import platform.UIKit.UIGestureRecognizerStateEnded
import platform.UIKit.UIPanGestureRecognizer
import platform.UIKit.UIPinchGestureRecognizer
import platform.UIKit.UITapGestureRecognizer
import platform.UIKit.UIView
import platform.UIKit.UIViewController
import platform.UIKit.NSTextAlignmentCenter
import platform.UIKit.UIApplication
import platform.UIKit.UIFont
import platform.darwin.dispatch_async
import platform.darwin.dispatch_get_global_queue
import platform.darwin.dispatch_get_main_queue
import platform.darwin.DISPATCH_QUEUE_PRIORITY_DEFAULT
import platform.darwin.simd_float4x4
import platform.posix.uname
import platform.posix.utsname
import sh.boulderme.core.Locate
import sh.boulderme.core.PhoneLocate
import sh.boulderme.core.Axes
import sh.boulderme.core.Blobs
import sh.boulderme.core.HoldLibrary
import sh.boulderme.core.HoldModel
import sh.boulderme.core.KeptLibraries
import sh.boulderme.core.KeptLibrary
import sh.boulderme.core.Picture
import sh.boulderme.core.captureName
import sh.boulderme.core.CameraPose
import sh.boulderme.core.CaptureFlow
import sh.boulderme.core.Reopen
import sh.boulderme.core.unplacedSaid
import sh.boulderme.core.CaptureSession
import sh.boulderme.core.CaptureUi
import sh.boulderme.core.Coverage
import sh.boulderme.core.GuideMesh
import sh.boulderme.core.ImuClock
import sh.boulderme.core.ImageStats
import sh.boulderme.core.Lens
import sh.boulderme.core.Exposure
import sh.boulderme.core.Features
import sh.boulderme.core.LICENCE
import sh.boulderme.core.Marker
import sh.boulderme.core.Phase
import sh.boulderme.core.Quality
import sh.boulderme.core.Quat
import sh.boulderme.core.SensorSample
import sh.boulderme.core.ShotIn
import sh.boulderme.core.Steadiness
import sh.boulderme.core.Similarity
import sh.boulderme.core.UploadState
import sh.boulderme.core.SceneryWalk
import sh.boulderme.core.Units
import sh.boulderme.core.Vec3
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.native.runtime.GC
import kotlin.native.runtime.NativeRuntimeApi

/** RGB for each Coverage.LEVEL_*: grey for what doesn't count, red to do, amber part done, green done, blue-grey skipped. */
private val LEVEL_RGB = arrayOf(floatArrayOf(0.55f, 0.55f, 0.55f), floatArrayOf(0.90f, 0.22f, 0.18f), floatArrayOf(0.96f, 0.68f, 0.16f),
    floatArrayOf(0.20f, 0.78f, 0.38f), floatArrayOf(0.40f, 0.50f, 0.72f))

private fun CFStringRef?.text(): String = CFBridgingRelease(CFRetain(this)) as String

private fun CValue<simd_float4x4>.column(i: Int): Vec3 = useContents { columns[i].value.let { Vec3(it.getFloatAt(0).toDouble(), it.getFloatAt(1).toDouble(), it.getFloatAt(2).toDouble()) } }

/** A camera as ARKit has it (x right, y up, z towards the viewer, relative to the picture as read out), for the core. */
private fun poseOf(camera: ARCamera): CameraPose {
    val t = camera.transform
    val k = camera.intrinsics.useContents { doubleArrayOf(columns[0].value.getFloatAt(0).toDouble(), columns[1].value.getFloatAt(1).toDouble(), columns[2].value.getFloatAt(0).toDouble(), columns[2].value.getFloatAt(1).toDouble()) }
    val (w, h) = camera.imageResolution.useContents { width.toInt() to height.toInt() }
    return CameraPose.fromGl(t.column(3), Quat.fromAxes(t.column(0), t.column(1), t.column(2)), Lens(k[0], k[1], k[2], k[3], w, h))
}

/** The camera reads its picture out on its side: a quarter turn clockwise shows it upright, with the phone held upright. */
private const val UPRIGHT_DEG = 90

/** How an iPhone's back camera is mounted, as Android would say it: its rows run down the phone. */
private const val SENSOR_ORIENTATION = 90

private fun machine(): String = memScoped { val u = alloc<utsname>(); uname(u.ptr); u.machine.toKString() }

/**
 * A capture on the phone: ARKit tracks where the phone is, the shared CaptureFlow says what to draw, what to say and
 * when to take a photo, and judges each one; this feeds it ARKit's frames and taps, draws the mesh and its targets over
 * the camera's picture with SceneKit, and saves the photos, each with its readings in its EXIF.
 *
 * ARKit's frames are read a dozen times a second by a timer rather than taken as it hands them out, and Kotlin's
 * memory is swept after each: a frame Kotlin has seen is kept until then, and ARKit stops giving pictures once many are.
 */
@OptIn(NativeRuntimeApi::class)
class CaptureController(private val app: App, mesh: String?, private val name: String, set: String? = null,
                        focus: sh.boulderme.core.Focus? = null,     // for BetaDrafts.FOCUS: the sets and holds chosen
                        reopen: String? = null,     // the id of a capture finished earlier, to carry on (Reopen)
                        gym: Boolean = false,       // a gym climb: its holds found by their colour (CaptureFlow's gym)
                        holds: Boolean = false,     // holds for the gym's library: every colour, from every side, with no turn on the spot
                        sweep: String? = null,      // a gym capture with no tapping (CaptureFlow's sweep): gym is then true too, for the gym's settings
                        splat: Boolean = false,     // the owner's capture of the scenery alone (CaptureFlow's splat): the turn and the walk round, no photos
                        private val done: (String?) -> Unit) : UIViewController(nibName = null, bundle = null) {
    private val plan = mesh?.let { app.store.plan(it) }?.let { p -> focus?.let { sh.boulderme.core.BetaDrafts.focused(p, it) } ?: p }
    private val guide: GuideMesh? = if (plan != null && mesh != null) app.store.guide(mesh) else null
    val id: String = reopen ?: ((NSDate().timeIntervalSince1970.toLong()).toString(36) + (100..999).random())
    private val dir = app.store.captureDir(id)
    init { plan?.let { app.store.keepPlan(id, it) } }
    private val core = CaptureSession(plan.takeIf { guide != null }, guide, id, IosStore.APP, machine(), NSDate().timeIntervalSince1970)
    private val flow = CaptureFlow(core.apply { licence = LICENCE; credit = this@CaptureController.app.store.credit.ifBlank { null }
        steadiness = Steadiness.of(this@CaptureController.app.store.steadiness) }, set, app.store.anonFirst,
        app.store.levelLimit, app.store.levelTilts, gym = gym && mesh == null && sweep == null,
        panorama = !(gym || plan?.gym == true) || app.store.gymPanorama, sceneryOn = !(gym || plan?.gym == true) || app.store.gymScenery, holds = holds && mesh == null, sweep = sweep, splat = splat).apply { onSettings = { limit, tilts -> this@CaptureController.app.store.levelLimit = limit; this@CaptureController.app.store.levelTilts = tilts }
            showCameras = this@CaptureController.app.store.shotCameras; showHints = this@CaptureController.app.store.moveHints }
    private val gymOn = flow.isGym
    private val holdFinder: HoldFinder? = if (gymOn) HoldFinder.load() else null      // B, where the app has the model
    init { flow.gymModel = holdFinder != null }
    init { if (gymOn) flow.gymNewOnly(app.store.gymNewOnly, quiet = true) }
    private var libraryTries = 0
    private var libraryAsked = false

    /**
     * The gym's hold library, for telling the holds found from those new to it: asked of the server for where the phone
     * is, once it has a fix (tried every two seconds for a minute: indoors they come slowly), and kept for next time;
     * with no signal, the one kept from a capture within the gym's reach of here, if there is one.
     */
    private fun gymLibrary() {
        if (!gymOn || libraryAsked) return
        val fix = app.sensors.fix
        if (fix == null) {
            if (libraryTries++ < 30) NSTimer.scheduledTimerWithTimeInterval(2.0, repeats = false) { _ -> if (timer != null) gymLibrary() }
            return
        }
        libraryAsked = true
        val kept = KeptLibraries.parse(app.store.gymLibraries)
        app.api.gymLibrary(fix.lat, fix.lng) { near, pack, failed ->
            val lib = pack?.let { HoldLibrary.parse(it) }
            if (near != null && lib != null) {
                app.store.gymLibraries = KeptLibraries.write(KeptLibraries.with(kept, KeptLibrary(near.id, near.name, fix.lat, fix.lng, lib.pack, NSDate().timeIntervalSince1970)))
                flow.gymLibrary(lib, near.name)
            } else if (failed) KeptLibraries.near(kept, fix.lat, fix.lng)?.let { flow.gymLibrary(HoldLibrary(it.pack), it.name) }
        }
    }
    init {
        if (reopen != null) flow.reopen(Reopen.record(Files.readText("$dir/capture.json")) ?: error("the record of $reopen can't be read"),
            Files.readBytes("$dir/points.bin"), Files.readText("$dir/capture-log.jsonl") ?: "")
    }
    private val locators = locators(app, plan.takeIf { guide != null })
    private val locBusy = BooleanArray(locators.size)      // main thread only: a frame goes only to a Locator that's free
    init {
        flow.canLocate = locators.isNotEmpty()
        if (plan != null) fetchLocatePack(app.store, app.api, plan.mesh)
    }
    private val sounds = Sounds()
    private val dingKept = app.store.dingKept; private val tickSame = app.store.tickSame
    private val arSession = flow.arBase ?: ("a" + (100000..999999).random())
    private val sceneView = ARSCNView()
    private val scene = SCNScene()
    private val ciContext = CIContext.context()
    private val background = dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT.toLong(), 0u)
    private var timer: NSTimer? = null
    private var ticks = 0
    private val imu = ImuClock()        // the accelerometer's readings, lined up with ARKit's frames
    private var clockSaid = 0
    private var clockUsed = 0.0
    private var cameraSet = false
    private var biasEv = 0.0        // the stops the camera is asked to expose by, off what it would choose (Exposure.bias())
    // how wide the photos are, in pixels: wider than the frames ARKit tracks with where it gives full-size ones (guessed at
    // 12 megapixels until the first comes), so that what's asked for is what a photo will show, not what a frame does
    private var stillWidth: Int? = null
    private var failed: String? = if (mesh != null && guide == null) "This mesh's download can't be read. Remove it and get it again." else null

    // what's drawn in the world
    private val guideNode = SCNNode()
    private var levels: IntArray? = null
    private var solid = false       // drawn as a thing of its own (the small model): nearer faces hide further ones
    private var positions: NSData? = null
    private val rings = HashMap<String, SCNNode>()
    private var drawn: List<Marker> = emptyList()
    private val camerasNode = SCNNode()     // where the kept photos were taken from (ShotCameras)
    private var camerasDrawn = -1

    // what's drawn over it
    private val hint = makeLabel("Starting the camera…", UIColor.whiteColor, bold = true, size = 18.0)
    private val note = makeLabel("", UIColor.whiteColor, size = 13.0)
    private val counts = makeLabel("", UIColor.whiteColor, size = 13.0)
    private val readings = makeLabel("", WARN, size = 13.0)       // what the last photo's readings lacked, which it was kept in spite of
    private val bar = UIProgressView(progressViewStyle = UIProgressViewStyle.UIProgressViewStyleDefault)
    private val arrow = makeLabel("➤", UIColor.whiteColor, bold = true, size = 72.0)
    private val flash = UIView()        // over the picture as a photo is taken
    // a lap's map (LapMap): from above, turned with the phone, its stops, the phone and the gaps round the rock
    private val lapMap = UIView()
    private val mapBox = UIView()
    private val mapRing = CAShapeLayer(); private val mapGaps = CAShapeLayer(); private val mapStops = CAShapeLayer(); private val mapPhone = CAShapeLayer()
    private val buttons = UIStackView()
    private var buttonsFor = ""
    private var ui = CaptureUi()
    private var whiteLocked = false

    // ---- the screen ---------------------------------------------------------------------------------------------------
    override fun viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor.blackColor
        sceneView.translatesAutoresizingMaskIntoConstraints = false
        sceneView.backgroundColor = UIColor.blackColor
        sceneView.automaticallyUpdatesLighting = false
        view.addSubview(sceneView)
        sceneView.addGestureRecognizer(UITapGestureRecognizer(target = this, action = NSSelectorFromString("tapped:")))
        // the small model turned, zoomed and moved as the site's viewer does a mesh: one finger turns it, two pinch and move it
        sceneView.addGestureRecognizer(UIPanGestureRecognizer(target = this, action = NSSelectorFromString("dragged:")).apply { maximumNumberOfTouches = 1u })
        sceneView.addGestureRecognizer(UIPinchGestureRecognizer(target = this, action = NSSelectorFromString("pinched:")))
        sceneView.scene = scene
        scene.rootNode.addChildNode(guideNode)
        scene.rootNode.addChildNode(camerasNode)
        guideNode.hidden = true

        val top = UIStackView()
        top.axis = UILayoutConstraintAxisVertical
        top.spacing = 4.0
        lapMap.backgroundColor = UIColor.blackColor.colorWithAlphaComponent(0.35)
        lapMap.layer.cornerRadius = 8.0
        lapMap.translatesAutoresizingMaskIntoConstraints = false
        mapRing.strokeColor = UIColor.whiteColor.colorWithAlphaComponent(0.4).CGColor; mapRing.fillColor = UIColor.whiteColor.colorWithAlphaComponent(0.5).CGColor; mapRing.lineWidth = 1.5
        mapGaps.strokeColor = WARN.CGColor; mapGaps.fillColor = null; mapGaps.lineWidth = 3.0
        mapStops.fillColor = UIColor(red = 0.5, green = 0.83, blue = 1.0, alpha = 1.0).CGColor
        mapPhone.fillColor = UIColor.whiteColor.CGColor; mapPhone.strokeColor = UIColor.whiteColor.CGColor; mapPhone.lineWidth = 2.0
        for (l in listOf(mapRing, mapGaps, mapStops, mapPhone)) lapMap.layer.addSublayer(l)
        mapBox.addSubview(lapMap)
        NSLayoutConstraint.activateConstraints(listOf(lapMap.widthAnchor.constraintEqualToConstant(MAP_PT), lapMap.heightAnchor.constraintEqualToConstant(MAP_PT),
            lapMap.leadingAnchor.constraintEqualToAnchor(mapBox.leadingAnchor), lapMap.topAnchor.constraintEqualToAnchor(mapBox.topAnchor),
            mapBox.heightAnchor.constraintEqualToConstant(MAP_PT)))
        mapBox.hidden = true
        for (v in listOf(hint, note, bar, mapBox, counts, readings)) top.addArrangedSubview(v)
        buttons.axis = UILayoutConstraintAxisVertical
        buttons.spacing = 6.0
        flash.backgroundColor = UIColor.whiteColor.colorWithAlphaComponent(0.45)
        flash.hidden = true
        flash.userInteractionEnabled = false
        flash.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(flash)
        arrow.textAlignment = NSTextAlignmentCenter
        arrow.hidden = true
        arrow.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(arrow)
        val safe = view.safeAreaLayoutGuide
        val constraints = ArrayList<NSLayoutConstraint>()
        constraints += listOf(sceneView.topAnchor.constraintEqualToAnchor(view.topAnchor), sceneView.bottomAnchor.constraintEqualToAnchor(view.bottomAnchor),
            sceneView.leadingAnchor.constraintEqualToAnchor(view.leadingAnchor), sceneView.trailingAnchor.constraintEqualToAnchor(view.trailingAnchor),
            flash.topAnchor.constraintEqualToAnchor(view.topAnchor), flash.bottomAnchor.constraintEqualToAnchor(view.bottomAnchor),
            flash.leadingAnchor.constraintEqualToAnchor(view.leadingAnchor), flash.trailingAnchor.constraintEqualToAnchor(view.trailingAnchor),
            arrow.centerXAnchor.constraintEqualToAnchor(view.centerXAnchor), arrow.centerYAnchor.constraintEqualToAnchor(view.centerYAnchor))
        for ((box, atTop) in listOf(top to true, buttons to false)) {
            val shade = UIView()         // a dark panel behind the words and the buttons, so that they read over any rock
            shade.backgroundColor = UIColor.blackColor.colorWithAlphaComponent(0.65)
            shade.layer.cornerRadius = 10.0
            shade.translatesAutoresizingMaskIntoConstraints = false
            box.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(shade)
            shade.addSubview(box)
            constraints += listOf(shade.leadingAnchor.constraintEqualToAnchor(safe.leadingAnchor, constant = 10.0), shade.trailingAnchor.constraintEqualToAnchor(safe.trailingAnchor, constant = -10.0),
                if (atTop) shade.topAnchor.constraintEqualToAnchor(safe.topAnchor, constant = 8.0) else shade.bottomAnchor.constraintEqualToAnchor(safe.bottomAnchor, constant = -8.0),
                box.topAnchor.constraintEqualToAnchor(shade.topAnchor, constant = 8.0), box.bottomAnchor.constraintEqualToAnchor(shade.bottomAnchor, constant = -8.0),
                box.leadingAnchor.constraintEqualToAnchor(shade.leadingAnchor, constant = 10.0), box.trailingAnchor.constraintEqualToAnchor(shade.trailingAnchor, constant = -10.0))
        }
        NSLayoutConstraint.activateConstraints(constraints)
        show(ui)
    }

    override fun viewWillAppear(animated: Boolean) {
        super.viewWillAppear(animated)
        UIApplication.sharedApplication.idleTimerDisabled = true
        if (failed == null && !ARWorldTrackingConfiguration.isSupported) failed = "This phone can't track its own position (it doesn't support ARKit's world tracking), which guided capture needs."
        if (failed == null) {
            val config = ARWorldTrackingConfiguration()
            // the camera's full-size pictures while it tracks, where the phone can give them
            ARWorldTrackingConfiguration.recommendedVideoFormatForHighResolutionFrameCapturing?.let { config.videoFormat = it; if (stillWidth == null) stillWidth = 4032 }
            config.planeDetection = ARPlaneDetectionHorizontal or ARPlaneDetectionVertical
            config.autoFocusEnabled = true         // holds are photographed from well under a metre
            if (ARWorldTrackingConfiguration.supportsSceneReconstruction(ARSceneReconstructionMesh)) config.sceneReconstruction = ARSceneReconstructionMesh   // with lidar, taps land on bare rock
            sceneView.session.runWithConfiguration(config)
            cameraSet = false
            biasEv = 0.0
            val f = config.videoFormat
            flow.event("camera", "device" to machine(), "ios" to UIDevice.currentDevice.systemVersion, "app" to IosStore.APP,
                "image" to f.imageResolution.useContents { "${width.toInt()}x${height.toInt()}" }, "fps" to f.framesPerSecond, "still_w" to stillWidth,
                "scene_mesh" to ARWorldTrackingConfiguration.supportsSceneReconstruction(ARSceneReconstructionMesh))
        }
        timer = NSTimer.scheduledTimerWithTimeInterval(1.0 / 12, repeats = true) { _ -> tick() }
        gymLibrary()
    }

    override fun viewWillDisappear(animated: Boolean) {
        super.viewWillDisappear(animated)
        timer?.invalidate()
        timer = null
        sceneView.session.pause()
        UIApplication.sharedApplication.idleTimerDisabled = false
    }

    /**
     * The camera's own settings, once it's running: its shutter never open longer than 1/120 s, so that a hand's shake
     * smears a full-size photo by under a pixel; iOS turns the gain up instead where the light is poor.
     */
    private fun setCamera() {
        val device = ARWorldTrackingConfiguration.configurableCaptureDeviceForPrimaryCamera ?: return
        if (!device.lockForConfiguration(null)) return
        device.setActiveMaxExposureDuration(CMTimeMake(1, 120))
        device.unlockForConfiguration()
        cameraSet = true
    }

    /**
     * A little less exposure than the camera would give, in sunlight, so that sunlit rock isn't blown out; none out of
     * it (Exposure.bias(), by the shutter time the camera is using). Looked at now and then, and said in the log when
     * it changes.
     */
    private fun setBias(exposure: Double) {
        val to = Exposure.bias(biasEv, exposure)
        if (to == biasEv) return
        val device = ARWorldTrackingConfiguration.configurableCaptureDeviceForPrimaryCamera ?: return
        if (!device.lockForConfiguration(null)) return
        device.setExposureTargetBias(to.toFloat().coerceIn(device.minExposureTargetBias, device.maxExposureTargetBias), completionHandler = null)
        device.unlockForConfiguration()
        biasEv = to
        flow.event("exposure_bias", "ev" to to, "exposure_s" to exposure)
    }

    /**
     * Holds the camera's white balance as it is, once photos start: one rock photographed with one balance textures as
     * one rock, not a patchwork. Its exposure is left to follow the light (a sunlit side and a shaded one can't share one),
     * and each photo says what its own was.
     */
    private fun lockWhite() {
        whiteLocked = true
        val device = ARWorldTrackingConfiguration.configurableCaptureDeviceForPrimaryCamera ?: return
        if (!device.isWhiteBalanceModeSupported(AVCaptureWhiteBalanceModeLocked) || !device.lockForConfiguration(null)) return
        device.setWhiteBalanceMode(AVCaptureWhiteBalanceModeLocked)
        device.unlockForConfiguration()
    }

    // ---- each look at ARKit's latest frame -----------------------------------------------------------------------------
    private fun tick() {
        ticks++
        val refused = AVCaptureDevice.authorizationStatusForMediaType(AVMediaTypeVideo).let { it == 1L || it == 2L }
        if (refused) failed = "Capturing needs the camera: allow it for this app in the phone's Settings."
        val frame = if (failed == null) sceneView.session.currentFrame else null
        if (frame == null) { show(ui.copy(text = failed ?: "Starting the camera…", phase = if (failed != null) Phase.FAILED else Phase.STARTING)); return }
        if (!cameraSet && ticks > 12) setCamera()
        if (cameraSet && ticks % 30 == 0) setBias(frame.camera.exposureDuration)
        val camera = frame.camera
        val tracking = camera.trackingState == ARTrackingState.ARTrackingStateNormal
        val now = app.sensors.now()
        if (tracking && ticks % 6 == 0) frame.rawFeaturePoints?.let { cloud ->
            val p = cloud.points
            if (p != null) for (i in 0 until cloud.count.toInt()) p[i].value.let { flow.addPoint(it.getFloatAt(0).toDouble(), it.getFloatAt(1).toDouble(), it.getFloatAt(2).toDouble()) }
            flow.tracked(cloud.count.toInt())
        }
        // the slow half of tightening the fit, off the main thread; its answer taken back on it
        flow.refineDue(now)?.let { work -> dispatch_async(background) { val found = flow.tighter(work); dispatch_async(dispatch_get_main_queue()) { flow.tightened(work, found) } } }
        val seen = poseOf(camera)
        val pose = stillWidth?.takeIf { it != seen.lens.w }?.let { w -> seen.copy(lens = seen.lens.scaledTo(w, (w.toDouble() * seen.lens.h / seen.lens.w).roundToInt())) } ?: seen
        // the accelerometer as it read when this frame's picture was taken, not as it reads now
        app.sensors.feed(imu)
        val clocked = if (tracking) imu.frame(frame.timestamp, seen.rot) else null
        clocked?.takeIf { clockSaid++ < 5 || abs(it.usedS - clockUsed) > 0.002 }?.let { clockUsed = it.usedS; flow.event("imu_clock", "offset_s" to it.offsetS,
            "fit_rad_s" to it.fitRadS, "motion_rad_s" to it.motionRadS, "taken" to it.taken, "used_s" to it.usedS, "newest_after_s" to it.lagS, "frame_age_s" to now - frame.timestamp) }
        val accel = imu.accelAt(frame.timestamp) ?: app.sensors.accel()
        val out = flow.frame(pose, tracking, app.sensors.gyro(), camera.exposureDuration, now, UPRIGHT_DEG, accel, SENSOR_ORIENTATION)
        out.levels?.let { levels = it; colour() }
        val fit = out.guide
        guideNode.hidden = fit == null
        if (fit != null) {
            if (guideNode.geometry == null) colour()
            guideNode.transform = matrix(fit)
            guideNode.opacity = if (out.solid) 0.5 else 0.45
            if (out.solid != solid) { solid = out.solid; (guideNode.geometry?.materials?.firstOrNull() as? SCNMaterial)?.writesToDepthBuffer = solid }
        }
        if (out.markers != drawn) { drawn = out.markers; mark(out.markers) }
        val cams = out.cameras
        camerasNode.hidden = cams == null || !tracking
        if (cams != null && cams.version != camerasDrawn) { camerasDrawn = cams.version; drawCameras(cams) }
        show(out.ui)
        if (out.tick && tickSame) sounds.tick()
        if (out.shoot) takeStill()
        else out.grab?.let { if (it == "locate") locateGrab(frame, seen) else grab(frame, seen, it, now) }
        GC.collect()        // lets go of the frame just read
    }

    private fun matrix(fit: Similarity): CValue<SCNMatrix4> {
        val a = fit.matrix()
        return cValue {
            m11 = a[0]; m12 = a[1]; m13 = a[2]; m14 = a[3]; m21 = a[4]; m22 = a[5]; m23 = a[6]; m24 = a[7]
            m31 = a[8]; m32 = a[9]; m33 = a[10]; m34 = a[11]; m41 = a[12]; m42 = a[13]; m43 = a[14]; m44 = a[15]
        }
    }

    /** The guide mesh, each face coloured by how done its patch is and shaded by which way it faces. */
    private fun colour() {
        val g = guide ?: return
        val n = g.faces * 3
        val pos = positions ?: FloatArray(n * 3).let { a ->
            for (f in 0 until g.faces) for (k in 0 until 3) { val v = g.vertex(g.indices[3 * f + k]); val at = (3 * f + k) * 3; a[at] = v.x.toFloat(); a[at + 1] = v.y.toFloat(); a[at + 2] = v.z.toFloat() }
            a.usePinned { NSData.dataWithBytes(it.addressOf(0), (a.size * 4).toULong()) }
        }.also { positions = it }
        val rgba = FloatArray(n * 4)
        val lv = levels
        for (f in 0 until g.faces) {
            val c = LEVEL_RGB[lv?.getOrNull(g.patch[f]) ?: Coverage.LEVEL_OUT]
            val normal = g.normal(f)
            val shade = (0.72 + 0.28 * (0.5 * normal.x + 0.7 * normal.y + 0.5 * normal.z)).toFloat().coerceIn(0.45f, 1f)
            for (k in 0 until 3) { val at = (3 * f + k) * 4; rgba[at] = c[0] * shade; rgba[at + 1] = c[1] * shade; rgba[at + 2] = c[2] * shade; rgba[at + 3] = 1f }
        }
        val colours = rgba.usePinned { NSData.dataWithBytes(it.addressOf(0), (rgba.size * 4).toULong()) }
        val index = IntArray(n) { it }
        val indices = index.usePinned { NSData.dataWithBytes(it.addressOf(0), (n * 4).toULong()) }
        val geometry = SCNGeometry.geometryWithSources(listOf(
            SCNGeometrySource.geometrySourceWithData(pos, SCNGeometrySourceSemanticVertex, n.toLong(), true, 3, 4, 0, 12),
            SCNGeometrySource.geometrySourceWithData(colours, SCNGeometrySourceSemanticColor, n.toLong(), true, 4, 4, 0, 16),
        ), listOf(SCNGeometryElement.geometryElementWithData(indices, SCNGeometryPrimitiveTypeTriangles, g.faces.toLong(), 4)))
        val m = SCNMaterial()
        m.lightingModelName = SCNLightingModelConstant      // its own colours as they are: the scene has no lights
        m.diffuse.contents = UIColor.whiteColor
        m.doubleSided = false           // only the faces towards the camera: the far side would only muddy it
        m.writesToDepthBuffer = solid
        geometry.materials = listOf(m)
        guideNode.geometry = geometry
    }

    /** Where the kept photos were taken from: ShotCameras' triangles as they are, seen through the rock and the mesh. */
    private fun drawCameras(d: ShotCameras.Drawn) {
        val n = d.corners
        if (n == 0) { camerasNode.geometry = null; return }
        val pos = d.xyz.usePinned { NSData.dataWithBytes(it.addressOf(0), (d.xyz.size * 4).toULong()) }
        val colours = d.rgba.usePinned { NSData.dataWithBytes(it.addressOf(0), (d.rgba.size * 4).toULong()) }
        val index = IntArray(n) { it }
        val indices = index.usePinned { NSData.dataWithBytes(it.addressOf(0), (n * 4).toULong()) }
        val geometry = SCNGeometry.geometryWithSources(listOf(
            SCNGeometrySource.geometrySourceWithData(pos, SCNGeometrySourceSemanticVertex, n.toLong(), true, 3, 4, 0, 12),
            SCNGeometrySource.geometrySourceWithData(colours, SCNGeometrySourceSemanticColor, n.toLong(), true, 4, 4, 0, 16),
        ), listOf(SCNGeometryElement.geometryElementWithData(indices, SCNGeometryPrimitiveTypeTriangles, (n / 3).toLong(), 4)))
        val m = SCNMaterial()
        m.lightingModelName = SCNLightingModelConstant
        m.diffuse.contents = UIColor.whiteColor
        m.doubleSided = true
        m.readsFromDepthBuffer = false
        m.writesToDepthBuffer = false
        geometry.materials = listOf(m)
        camerasNode.geometry = geometry
        camerasNode.renderingOrder = 5      // over the mesh, under the rings
    }

    /**
     * Rings in the world: holds, edges and marked spots, coloured by how done they are; the one being asked for in white.
     * A hold's is its role's colour (on the small model, the ring alone, a little see-through); a spot tapped to line
     * the mesh up is a white cross edged in black, unlike any hold.
     */
    private fun mark(markers: List<Marker>) {
        val seen = HashSet<String>()
        for (m in markers) {
            seen.add(m.id)
            // a hold: its ring is its role's colour, as the site draws it (a gym climb's, the climb's own), with how done it is in its middle
            val role = m.rgb?.let { c -> listOf((c shr 16 and 0xff) / 255f, (c shr 8 and 0xff) / 255f, (c and 0xff) / 255f) } ?: core.plan?.roleColor(m.role)
            val key = "${m.id}/${m.level}/${m.current}/${(m.radiusM * 100).roundToInt()}/${m.role}/${m.rgb}"
            var node = rings[m.id]
            if (node == null || node.name != key) {
                node?.removeFromParentNode()
                if (m.kind == CaptureFlow.ALIGN) {
                    node = cross(m.radiusM)
                    node.name = key
                    scene.rootNode.addChildNode(node)
                    rings[m.id] = node
                    node.position = SCNVector3Make(m.world.x.toFloat(), m.world.y.toFloat(), m.world.z.toFloat())
                    continue
                }
                val r = m.radiusM * (if (m.current) 1.25 else 1.0)
                val torus = SCNTorus.torusWithRingRadius(r, pipeRadius = r * 0.12)
                val c = LEVEL_RGB[m.level.coerceIn(0, LEVEL_RGB.size - 1)]
                val mat = SCNMaterial()
                mat.lightingModelName = SCNLightingModelConstant
                mat.diffuse.contents = if (role != null) UIColor.colorWithRed(role[0].toDouble(), role[1].toDouble(), role[2].toDouble(), 1.0)
                    else if (m.current) UIColor.whiteColor else UIColor.colorWithRed(c[0].toDouble(), c[1].toDouble(), c[2].toDouble(), 1.0)
                mat.readsFromDepthBuffer = false        // seen through the rock and the mesh, wherever they are
                if (m.kind == CaptureFlow.MODEL_HOLD) mat.transparency = 0.75
                torus.materials = listOf(mat)
                val ring = SCNNode.nodeWithGeometry(torus)
                ring.renderingOrder = 10
                ring.eulerAngles = SCNVector3Make((kotlin.math.PI / 2).toFloat(), 0f, 0f)        // a torus lies flat: stood up, it faces the camera
                node = SCNNode()
                node.name = key
                node.constraints = listOf(SCNBillboardConstraint.billboardConstraint())
                node.addChildNode(ring)
                if (role != null && m.kind != CaptureFlow.MODEL_HOLD) {
                    val dot = SCNSphere.sphereWithRadius(r * 0.22)
                    val inside = SCNMaterial()
                    inside.lightingModelName = SCNLightingModelConstant
                    inside.diffuse.contents = if (m.current) UIColor.whiteColor else UIColor.colorWithRed(c[0].toDouble(), c[1].toDouble(), c[2].toDouble(), 1.0)
                    inside.readsFromDepthBuffer = false
                    dot.materials = listOf(inside)
                    val middle = SCNNode.nodeWithGeometry(dot)
                    middle.renderingOrder = 10
                    node.addChildNode(middle)
                }
                scene.rootNode.addChildNode(node)
                rings[m.id] = node
            }
            node.position = SCNVector3Make(m.world.x.toFloat(), m.world.y.toFloat(), m.world.z.toFloat())
        }
        for (gone in rings.keys.filter { it !in seen }) rings.remove(gone)?.removeFromParentNode()
    }

    /** A white cross r across each way from its middle, edged in black, facing the camera. */
    private fun cross(r: Double): SCNNode {
        val node = SCNNode()
        node.constraints = listOf(SCNBillboardConstraint.billboardConstraint())
        for ((colour, thick, order) in listOf(Triple(UIColor.blackColor, 0.3, 10L), Triple(UIColor.whiteColor, 0.16, 11L))) for (turn in listOf(1, -1)) {
            val bar = SCNBox.boxWithWidth(2 * r * (1 + thick * 0.3), height = r * thick, length = r * 0.01, chamferRadius = 0.0)
            val mat = SCNMaterial()
            mat.lightingModelName = SCNLightingModelConstant
            mat.diffuse.contents = colour
            mat.readsFromDepthBuffer = false
            bar.materials = listOf(mat)
            val arm = SCNNode.nodeWithGeometry(bar)
            arm.renderingOrder = order
            arm.eulerAngles = SCNVector3Make(0f, 0f, (turn * kotlin.math.PI / 4).toFloat())
            node.addChildNode(arm)
        }
        return node
    }

    // ---- taps ---------------------------------------------------------------------------------------------------------
    /** The ray a point of the screen looks along, in the world. */
    private fun ray(x: Double, y: Double): Pair<Vec3, Vec3> {
        val near = sceneView.unprojectPoint(SCNVector3Make(x.toFloat(), y.toFloat(), 0f)).useContents { Vec3(this.x.toDouble(), this.y.toDouble(), this.z.toDouble()) }
        val far = sceneView.unprojectPoint(SCNVector3Make(x.toFloat(), y.toFloat(), 1f)).useContents { Vec3(this.x.toDouble(), this.y.toDouble(), this.z.toDouble()) }
        return near to (far - near).unit()
    }

    @ObjCAction
    fun dragged(g: UIPanGestureRecognizer) {
        if (!flow.modelShown) return
        val (dx, dy) = g.translationInView(sceneView).useContents { x to y }
        g.setTranslation(CGPointMake(0.0, 0.0), inView = sceneView)
        val h = sceneView.bounds.useContents { size.height }.takeIf { it > 0 } ?: return
        flow.orbitGhost(360 * dx / h, 360 * dy / h)       // a drag the screen's height: a whole turn, as the site's viewer
    }

    private var pinchAt: Pair<Double, Double>? = null
    @ObjCAction
    fun pinched(g: UIPinchGestureRecognizer) {
        val (x, y) = g.locationInView(sceneView).useContents { x to y }
        val was = pinchAt
        val on = g.state != UIGestureRecognizerStateEnded && g.state != UIGestureRecognizerStateCancelled && g.numberOfTouches >= 2u
        pinchAt = if (on) x to y else null      // a finger lifted moves the middle of them: not a move of the model
        if (!flow.modelShown || !on) return
        val (from, along) = ray(x, y)
        flow.zoomGhost(g.scale, from, along)
        g.scale = 1.0
        if (was != null) flow.panGhost(from, ray(was.first, was.second).second, along)       // the fingers moved together: it goes with them
    }

    @ObjCAction
    fun tapped(g: UITapGestureRecognizer) {
        val (x, y) = g.locationInView(sceneView).useContents { x to y }
        val (near, along) = ray(x, y)
        val frame = if (flow.isGym) sceneView.session.currentFrame else null
        val picture: (() -> Pair<Picture, CameraPose>?)? = frame?.let { f -> {
            val pose = poseOf(f.camera)
            val turn = Axes.uprightTurn(Axes.downInImage(pose), UPRIGHT_DEG)
            colourPicture(f.capturedImage, turn)?.let { it to pose.turned(turn) }
        } }
        flow.tap(near, along, picture) {
            // where ARKit says that point of the screen meets the world: the lidar's surface, a plane it's found, or its best guess at one
            val query = sceneView.raycastQueryFromPoint(CGPointMake(x, y), allowingTarget = ARRaycastTarget.ARRaycastTargetEstimatedPlane, alignment = ARRaycastTargetAlignment.ARRaycastTargetAlignmentAny)
            val hit = query?.let { sceneView.session.raycast(it).firstOrNull() as? ARRaycastResult }
            hit?.worldTransform?.column(3)
        }
    }

    // ---- a photo ------------------------------------------------------------------------------------------------------
    private fun takeStill() {
        sceneView.session.captureHighResolutionFrameWithCompletion { frame, _ ->
            dispatch_async(dispatch_get_main_queue()) {
                // a phone that gives no full-size picture while it tracks: the frame it tracks with, as it is
                val f = frame ?: sceneView.session.currentFrame
                if (f == null) flow.noShot("The camera gave no picture.") else still(f)
            }
        }
    }

    private fun still(frame: ARFrame) {
        val camera = frame.camera
        val pose = poseOf(camera)
        stillWidth = pose.lens.w
        val tracking = camera.trackingState == ARTrackingState.ARTrackingStateNormal
        val sample = app.sensors.sample()
        // how the phone was turning and moving as the picture was taken, not as it's judged once its pixels are read
        app.sensors.feed(imu)
        val gyro = (imu.gyroAt(frame.timestamp) ?: sample.gyro)?.norm ?: 0.0
        val speed = flow.speedNow()
        val exposure = camera.exposureDuration
        val iso = ((frame.exifData["ISOSpeedRatings"] as? List<*>)?.firstOrNull() as? Number)?.toDouble()
        val now = app.sensors.now()
        val unix = NSDate().timeIntervalSince1970
        val buffer = frame.capturedImage
        // stored upright (the sensor reads its picture out on its side), with the camera and its lens as that picture has them
        val turn = Axes.uprightTurn(Axes.downInImage(pose), UPRIGHT_DEG)
        dispatch_async(background) {
            val (stats, features) = lumaStats(buffer, turn)
            // a gym climb's: its patches of one colour (A), and those within the holds the model finds (B), to find the climb's holds in
            val pic = if (gymOn) colourPicture(buffer, turn) else null
            val blobs = pic?.let { runCatching { Blobs.find(it) }.getOrNull() }
            val modelBlobs = pic?.let { p -> holdFinder?.let { HoldModel.blobs(p, it) } }
            dispatch_async(dispatch_get_main_queue()) {
                val stored = pose.turned(turn)
                val out = flow.shot(ShotIn(stored, sample, stats, exposure, iso, null, tracking, arSession, now, unix, SENSOR_ORIENTATION, gyro, turn,
                    features = features, blobs = blobs, modelBlobs = modelBlobs, speedMS = speed))
                if (out.kept && dingKept) sounds.ding()
                if (out.kept) dispatch_async(background) {
                    val ok = writeJpeg(frame, "$dir/photos/${out.record.name}", out.userComment, sample, stored.lens, exposure, turn, unix)
                    dispatch_async(dispatch_get_main_queue()) { if (ok) save() else flow.say("A photo couldn't be saved.") }
                }
            }
        }
    }

    /**
     * Keeps the frame the tracking has now for the scenery round the rock (CaptureFlow's grab), with the tracking's own
     * lens (`pose`, not a still's): stored upright as a photo is, in the capture's scenery/, never with its photos.
     */
    private fun grab(frame: ARFrame, pose: CameraPose, kind: String, now: Double) {
        val buffer = frame.capturedImage
        val sample = app.sensors.sample()
        val exposure = frame.camera.exposureDuration
        val gyro = app.sensors.gyro()
        val unix = NSDate().timeIntervalSince1970
        val turn = Axes.uprightTurn(Axes.downInImage(pose), UPRIGHT_DEG)
        dispatch_async(background) {
            val (stats, _) = lumaStats(buffer, turn, features = false)
            dispatch_async(dispatch_get_main_queue()) {
                val stored = pose.turned(turn)
                val shot = flow.scenery(kind, stored, now, arSession, turn, stats, gyro, exposure)
                if (shot.hand && dingKept) sounds.ding()
                Files.mkdirs("$dir/scenery")
                dispatch_async(background) {
                    val ok = writeJpeg(frame, "$dir/scenery/${shot.name}", "", sample, stored.lens, exposure, turn, unix, SCENERY_QUALITY)
                    dispatch_async(dispatch_get_main_queue()) { if (!ok) flow.say("A frame of the scenery couldn't be saved.") }
                }
            }
        }
    }

    /** Hands the frame the tracking has now to each Locator that isn't busy with another (CaptureFlow.locateFrame()). */
    private fun locateGrab(frame: ARFrame, pose: CameraPose) {
        val buffer = frame.capturedImage
        val p = plan ?: return
        dispatch_async(background) {
            val grey = greyOf(buffer)
            dispatch_async(dispatch_get_main_queue()) {
                if (grey == null) { flow.noGrab("no picture"); return@dispatch_async }
                val f = flow.locateFrame(grey.first, grey.second, grey.third, pose)
                for ((i, named) in locators.withIndex()) {
                    if (locBusy[i]) continue
                    locBusy[i] = true
                    dispatch_async(background) {
                        Locate.start(named.second, p, listOf(f)) { found ->
                            dispatch_async(dispatch_get_main_queue()) { locBusy[i] = false; flow.located(found, named.first) }
                        }
                    }
                }
            }
        }
    }

    /** The camera's picture's brightness (its first plane), w by h with no padding, halved to at most about PhoneLocate.SIDE * 1.4 across. */
    private fun greyOf(buffer: CVPixelBufferRef?): Triple<ByteArray, Int, Int>? {
        if (buffer == null || CVPixelBufferGetPlaneCount(buffer) < 1uL) return null
        CVPixelBufferLockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        try {
            val w = CVPixelBufferGetWidthOfPlane(buffer, 0u).toInt(); val h = CVPixelBufferGetHeightOfPlane(buffer, 0u).toInt()
            val stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0u).toInt()
            val base = CVPixelBufferGetBaseAddressOfPlane(buffer, 0u) ?: return null
            return PhoneLocate.shrink(base.readBytes(stride * (h - 1) + w), w, h, stride)
        } finally {
            CVPixelBufferUnlockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        }
    }

    /** The camera's picture small and in colour (its brightness plane and its CbCr one), turned by `turn` as the photo is stored: a gym climb's. */
    private fun colourPicture(buffer: CVPixelBufferRef?, turn: Int): Picture? {
        if (buffer == null || CVPixelBufferGetPlaneCount(buffer) < 2uL) return null
        CVPixelBufferLockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        try {
            val w = CVPixelBufferGetWidthOfPlane(buffer, 0u).toInt(); val h = CVPixelBufferGetHeightOfPlane(buffer, 0u).toInt()
            val stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0u).toInt()
            val cStride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 1u).toInt(); val ch = CVPixelBufferGetHeightOfPlane(buffer, 1u).toInt()
            val cw = CVPixelBufferGetWidthOfPlane(buffer, 1u).toInt()
            val luma = CVPixelBufferGetBaseAddressOfPlane(buffer, 0u)?.readBytes(stride * (h - 1) + w) ?: return null
            val chroma = CVPixelBufferGetBaseAddressOfPlane(buffer, 1u)?.readBytes(cStride * (ch - 1) + cw * 2) ?: return null
            return Picture.ofYuv(luma, stride, chroma, 0, cStride, w, h, vFirst = false, turn = turn)
        } catch (e: Exception) {
            return null
        } finally {
            CVPixelBufferUnlockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        }
    }

    /** A photo's stats from its brightness (the first plane of the camera's picture), and its corners (Features), for a picture stored turned by `turn`. */
    private fun lumaStats(buffer: CVPixelBufferRef?, turn: Int, features: Boolean = true): Pair<ImageStats?, Features?> {
        if (buffer == null || CVPixelBufferGetPlaneCount(buffer) < 1uL) return null to null
        CVPixelBufferLockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        try {
            val w = CVPixelBufferGetWidthOfPlane(buffer, 0u).toInt(); val h = CVPixelBufferGetHeightOfPlane(buffer, 0u).toInt()
            val stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0u).toInt()
            val base = CVPixelBufferGetBaseAddressOfPlane(buffer, 0u) ?: return null to null
            val luma = base.readBytes(stride * (h - 1) + w)
            return Quality.imageStats(luma, w, h, stride) to if (features) runCatching { Features.of(luma, w, h, stride, turn) }.getOrNull() else null
        } finally {
            CVPixelBufferUnlockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly)
        }
    }

    /** The picture as a JPEG, turned upright (clockwise by `turn`), with its readings in its EXIF. `lens` is the stored picture's. */
    private fun writeJpeg(frame: ARFrame, path: String, comment: String, s: SensorSample, lens: Lens, exposure: Double, turn: Int, unix: Double,
                          quality: Double = 0.92): Boolean {
        // applying an EXIF orientation is Core Image's way of turning a picture so that it shows as that orientation says
        val image = CIImage.imageWithCVPixelBuffer(frame.capturedImage).imageByApplyingOrientation(when (turn) { 90 -> 6; 180 -> 3; 270 -> 8; else -> 1 })
        val cg = ciContext.createCGImage(image, fromRect = image.extent) ?: return false
        val stamp = NSDateFormatter().apply { locale = NSLocale(localeIdentifier = "en_US_POSIX"); dateFormat = "yyyy:MM:dd HH:mm:ss" }      // whatever calendar and clock the phone shows
            .stringFromDate(NSDate.dateWithTimeIntervalSince1970(unix))
        // as Foundation's own numbers and dictionaries, which is what ImageIO is sure to read
        fun n(x: Double) = NSNumber.numberWithDouble(x)
        fun n(x: Int) = NSNumber.numberWithInt(x)
        fun dict(m: Map<Any?, *>) = NSDictionary.dictionaryWithDictionary(m)
        val exif = mutableMapOf<Any?, Any?>(kCGImagePropertyExifUserComment.text() to comment, kCGImagePropertyExifDateTimeOriginal.text() to stamp,
            kCGImagePropertyExifExposureTime.text() to n(exposure), kCGImagePropertyExifFocalLenIn35mmFilm.text() to n((lens.fx / maxOf(lens.w, lens.h) * 36.0).roundToInt()))
        val props = mutableMapOf<Any?, Any?>(kCGImagePropertyOrientation.text() to n(1), kCGImageDestinationLossyCompressionQuality.text() to n(quality), kCGImagePropertyExifDictionary.text() to dict(exif),
            kCGImagePropertyTIFFDictionary.text() to dict(mapOf<Any?, Any?>(kCGImagePropertyTIFFMake.text() to "Apple", kCGImagePropertyTIFFModel.text() to machine(), kCGImagePropertyTIFFSoftware.text() to "BoulderMesh ${IosStore.VERSION}")))
        val gps = mutableMapOf<Any?, Any?>()
        s.gps?.let { g ->
            gps[kCGImagePropertyGPSLatitude.text()] = n(abs(g.lat)); gps[kCGImagePropertyGPSLatitudeRef.text()] = if (g.lat >= 0) "N" else "S"
            gps[kCGImagePropertyGPSLongitude.text()] = n(abs(g.lng)); gps[kCGImagePropertyGPSLongitudeRef.text()] = if (g.lng >= 0) "E" else "W"
            g.alt?.let { gps[kCGImagePropertyGPSAltitude.text()] = n(abs(it)); gps[kCGImagePropertyGPSAltitudeRef.text()] = n(if (it >= 0) 0 else 1) }
            gps[kCGImagePropertyGPSHPositioningError.text()] = n(g.accM)
        }
        s.headingDeg?.let { gps[kCGImagePropertyGPSImgDirection.text()] = n(it); gps[kCGImagePropertyGPSImgDirectionRef.text()] = "T" }
        if (gps.isNotEmpty()) props[kCGImagePropertyGPSDictionary.text()] = dict(gps)
        val url: CFURLRef? = CFBridgingRetain(NSURL.fileURLWithPath(path))?.reinterpret()
        val type = CFStringCreateWithCString(null, "public.jpeg", kCFStringEncodingUTF8)
        val dictionary: CFDictionaryRef? = CFBridgingRetain(dict(props))?.reinterpret()
        val dest = if (url != null && type != null) CGImageDestinationCreateWithURL(url, type, 1u, null) else null
        var ok = false
        if (dest != null) {
            CGImageDestinationAddImage(dest, cg, dictionary)
            ok = CGImageDestinationFinalize(dest)
            CFRelease(dest)
        }
        for (held in listOf(dictionary, type, url)) if (held != null) CFRelease(held)      // releasing nothing at all is a crash
        CGImageRelease(cg)
        return ok
    }

    /** Writes the capture's record and what's to upload beside its photos: after each photo kept, so that one cut short isn't lost. */
    private fun save(last: Boolean = false) {
        core.place = app.sensors.place.result()
        Files.write("$dir/capture.json", core.record(NSDate().timeIntervalSince1970).json())
        Files.write("$dir/capture-log.jsonl", flow.logText())
        // and the points ARKit tracked, for whatever places the photos on the server: now and then, and at the end
        if (last || core.shotCount % 8 == 1) Files.write("$dir/points.bin", flow.points())
        // nothing's sent before it's finished; a capture carried on keeps what it had
        app.store.saveUpload(id, (app.store.upload(id) ?: UploadState(name = if (flow.splat) name else captureName(name))).copy(mesh = plan?.mesh, photos = core.shotCount, splat = flow.splat))
    }

    // ---- what's said and offered ---------------------------------------------------------------------------------------
    private fun show(now: CaptureUi) {
        ui = now
        if (now.phase == Phase.CAPTURE && !whiteLocked) lockWhite()
        hint.text = failed ?: now.text
        hint.textColor = if (failed != null) BAD else UIColor.whiteColor
        // with what became of the turn's down when the tracking lost its place, until dismissed
        note.text = listOf(now.target, now.note, now.downNote).filter { it.isNotEmpty() }.joinToString("\n")
        note.hidden = now.note.isEmpty() && now.target.isEmpty() && now.downNote.isEmpty()
        note.textColor = if (now.note.startsWith("Not kept") || now.turnAgain) WARN else UIColor.whiteColor
        val levelling = now.phase == Phase.LEVEL && failed == null && now.tracking
        val capturing = now.phase == Phase.CAPTURE && now.total > 0
        val walking = now.phase == Phase.SCENERY
        bar.hidden = !capturing && !levelling && !walking
        counts.hidden = !capturing && !levelling && !walking
        if (walking) {
            bar.progress = now.done.toFloat() / maxOf(1, now.total)
            counts.text = if (now.splat) "${now.done}/${now.total} directions round the middle · ${now.scenery} frames · walking ${Units.metres(now.ringM)} out"
                else "${now.done}/${now.total} directions round the rock · ${now.scenery} frames of the scenery (a backdrop: they needn't be perfect)"
        }
        if (levelling) {
            bar.progress = now.done.toFloat() / maxOf(1, now.total)
            val l = now.level
            // how still, as a bar running to three times what's acceptable, with a mark at it
            val meter = l?.let { val k = (it.wobbleNow / it.wobbleOk * 4).toInt().coerceIn(0, 12)
                (0 until 12).joinToString("") { i -> if (i == 4) "|" else if (i < k) "■" else "□" } }
            counts.text = listOfNotNull("${now.done} of ${now.total} directions faced", meter?.let { "$it  ${l.steadyText()}" }, l?.agreeText(), l?.limitText()).joinToString("\n")
        }
        mapBox.hidden = !(capturing && now.map != null)
        if (capturing && now.map != null) {
            drawMap(now.map!!)
            bar.progress = now.done.toFloat() / maxOf(1, now.total)
            counts.text = listOfNotNull("${now.stops} stop${if (now.stops == 1) "" else "s"}", "${now.kept} photos", if (now.rejected > 0) "${now.rejected} not kept" else null).joinToString(" · ")
        }
        else if (capturing) {
            bar.progress = now.done.toFloat() / now.total
            counts.text = listOfNotNull(now.gym?.line(), now.gym?.libraryLine(),
                "${now.done}/${now.total} ${if (now.guided || now.sweep) "parts" else now.gym?.takeIf { now.holdsOnly }?.counted() ?: "sides and spots"}", if (now.holds > 0 && now.guided) "${now.holdsDone}/${now.holds} holds" else null,
                "${now.kept} photos", if (now.rejected > 0) "${now.rejected} not kept" else null).joinToString(" · ")
        }
        // a direction to face again, or an agreement asked for that's no better than the phone's own, in the warning's colour
        val redo = if (levelling) listOfNotNull(now.level?.redoText(), now.level?.takeIf { !it.helps }?.limitText()).joinToString("\n").ifEmpty { null } else null
        readings.text = redo ?: now.sensors
        readings.hidden = redo == null && !(now.phase == Phase.CAPTURE && now.sensors.isNotEmpty())
        // which way to turn, when what's wanted is out of the picture
        val turn = (now.phase == Phase.CAPTURE || now.phase == Phase.SCENERY) && hypot(now.turnX, now.turnY) > 0.3
        arrow.hidden = !turn
        flash.hidden = !now.flash
        if (turn) arrow.transform = CGAffineTransformMakeRotation(atan2(-now.turnY, now.turnX))     // the screen's y runs down
        val want = "${now.phase}/${now.auto}/${now.steadiness}/${now.canSkip}/${now.reach}/${now.canCard}/${now.card}/${now.askMore}/${now.scenery > 0}/${now.marking}/${now.guided}/${now.pairs > 0}/${now.kept > 0}/${now.waiting}/${now.ring}/${now.canUnmark}/${now.downNote.isNotEmpty()}/${now.turnAgain}/${now.level?.canLooser}/${now.level?.canStricter}/${now.gym?.copy(holds = 0, done = 0, known = 0)}/${now.ringM}"
        if (want != buttonsFor) { buttonsFor = want; offer(now) }
    }

    /** Draws a lap's map (LapMap.drawn()) into its layers. */
    private fun drawMap(map: LapMap) {
        val d = map.drawn(MAP_PT, MAP_PT)
        fun dot(path: UIBezierPath, at: LapMap.At, r: Double) = path.appendPath(UIBezierPath.bezierPathWithOvalInRect(CGRectMake(at.x - r, at.y - r, 2 * r, 2 * r)))
        val ring = UIBezierPath()
        d.centre?.let { c -> if (d.ringR > 0) ring.appendPath(UIBezierPath.bezierPathWithOvalInRect(CGRectMake(c.x - d.ringR, c.y - d.ringR, 2 * d.ringR, 2 * d.ringR))); dot(ring, c, 3.0) }
        mapRing.path = ring.CGPath
        val gaps = UIBezierPath()
        for (g in d.gaps) { gaps.moveToPoint(CGPointMake(g[0].x, g[0].y)); for (q in g.drop(1)) gaps.addLineToPoint(CGPointMake(q.x, q.y)) }
        mapGaps.path = gaps.CGPath
        val stops = UIBezierPath()
        for ((at, r) in d.stops) dot(stops, at, r)
        mapStops.path = stops.CGPath
        val phone = UIBezierPath()
        dot(phone, d.phone, 4.0); phone.moveToPoint(CGPointMake(d.phone.x, d.phone.y)); phone.addLineToPoint(CGPointMake(d.tip.x, d.tip.y))
        mapPhone.path = phone.CGPath
    }

    /** The gym climb's holds found and not yet checked, over the camera, to keep or reject. */
    private fun checkHolds() {
        val holds = flow.gymToCheck()
        if (holds.isEmpty()) return
        val form = CheckHoldsForm(holds, "$dir/photos") { keep -> if (keep != null) flow.gymCheck(keep, holds.map { it.id }.filter { it !in keep }) }
        presentViewController(UINavigationController(rootViewController = form.screen), animated = true, completion = null)
    }

    private fun offer(now: CaptureUi) {
        for (v in buttons.arrangedSubviews) (v as? UIView)?.removeFromSuperview()
        if (now.downNote.isNotEmpty() && now.phase != Phase.LEVEL) buttons.addArrangedSubview(makeRow(*listOfNotNull(
            if (now.turnAgain) makeButton("Turn again", Look.FILLED) { flow.turnAgain() } else null,
            makeButton(if (now.turnAgain) "Not now" else "OK") { flow.dismissDownNote() }).toTypedArray()))
        val any = kept(now)
        val leave = makeButton(if (any) "Finish" else "Leave", if (any) Look.FILLED else Look.PLAIN, color = if (any) GOOD else UIColor.whiteColor) { leave() }
        // the scenery alone: how far out the walk goes, before its middle is tapped and while walking
        val resize = if (now.splat) arrayOf<UIView>(makeButton("Wider", enabled = now.ringM < SceneryWalk.RING_MOST_M) { flow.resizeWalk(true) },
            makeButton("Narrower", enabled = now.ringM > SceneryWalk.RING_LEAST_M) { flow.resizeWalk(false) }) else emptyArray<UIView>()
        when (now.phase) {
            Phase.LEVEL -> {
                buttons.addArrangedSubview(makeRow(makeButton("Looser", enabled = now.level?.canLooser ?: false) { flow.looser() },
                    makeButton("Stricter", enabled = now.level?.canStricter ?: false) { flow.stricter() }))
                buttons.addArrangedSubview(makeRow(makeButton("Skip: trust the phone's own", Look.PLAIN, color = UIColor.whiteColor) {
                    confirm("Go on without the turn?", flow.skipWarning(), "Skip it", "Do the turn") { flow.skipLevel() } }, leave))
            }
            Phase.GHOST, Phase.ROCK -> {
                buttons.addArrangedSubview(makeRow(makeButton("Turn it") { flow.turnGhost(45.0) }, makeButton("Bring it here") { flow.bringGhost() }))
                buttons.addArrangedSubview(if (now.pairs > 0 || now.phase == Phase.ROCK) makeRow(makeButton("Start again", Look.PLAIN) { flow.restartAlign() }, leave) else makeRow(leave))
            }
            Phase.CONFIRM -> {
                buttons.addArrangedSubview(makeRow(makeButton("It fits: start", Look.FILLED) { flow.confirmFit() }, makeButton("Add a spot") { flow.addSpot() }))
                buttons.addArrangedSubview(makeRow(makeButton("Start again", Look.PLAIN) { flow.restartAlign() }, leave))
            }
            Phase.CAPTURE -> {
                if (now.askMore > 0) buttons.addArrangedSubview(makeRow(makeButton("Photograph ${if (now.askMore == 1) "it" else "them"} too", Look.FILLED) { flow.more(true) }, makeButton("No") { flow.more(false) }))
                buttons.addArrangedSubview(makeRow(makeButton(if (now.waiting) "Hold still…" else "Take", Look.FILLED) { flow.shutter() }, makeButton(if (now.auto) "Auto: on" else "Auto: off") { flow.setAuto(!now.auto) }, leave))
                now.gym?.takeIf { it.unchecked > 0 }?.let { g ->
                    buttons.addArrangedSubview(makeLabel(g.uncheckedLine(), WARN, size = 13.0))
                    buttons.addArrangedSubview(makeRow(makeButton("Check them", Look.FILLED) { checkHolds() },
                        makeButton("Keep all") { flow.gymCheck(null, emptyList()) }, makeButton("Reject all") { flow.gymCheck(emptyList(), null) }))
                }
                now.gym?.let { g ->
                    buttons.addArrangedSubview(makeRow(makeButton(g.addLabel()) { flow.gymTap("add") },
                        makeButton(g.dropLabel()) { flow.gymTap("drop") }, makeButton("Skip this", enabled = now.canSkip) { flow.skip() }))
                    // only the holds new to the gym's library, ringed in magenta and asked for from every side
                    val row = listOfNotNull(if (g.all || g.library >= 0) makeButton(g.newOnlyLabel()) { app.store.gymNewOnly = !g.newOnly; flow.gymNewOnly(!g.newOnly) } else null,
                        if (g.colourMatters) makeButton("Colour: narrower", enabled = g.tolerance > 0) { flow.gymNarrower() } else null,
                        if (g.colourMatters) makeButton("Colour: wider", enabled = g.tolerance < g.tolerances - 1) { flow.gymWider() } else null,
                        // holds for the library: only those tapped, unless the others in the photos are asked for too (to check)
                        if (g.all) makeButton(g.othersLabel()) { flow.gymOthers(!g.others) } else null,
                        if (g.finders.size > 1 && (!g.all || g.others)) makeButton("Found by: ${g.finder}") { flow.gymFinder(g.finders[(g.finders.indexOf(g.finder) + 1) % g.finders.size]) } else null)
                    if (row.isNotEmpty()) buttons.addArrangedSubview(makeRow(*row.toTypedArray()))
                }
                (if (now.guided) makeRow(makeButton("Skip this", enabled = now.canSkip) { flow.skip() }, makeButton("Doing: ${now.reach}") { flow.toggleWide() },
                        *(if (now.canCard || now.card) arrayOf(makeButton(if (now.card) "No card" else "Card photo") { flow.toggleCard() }) else emptyArray()))
                    // holds for the library: Add a hold is Mark a hold; and there's nothing to walk round, only a side of a hold to leave out
                    // a part of the wall, framed: one out of reach can be passed over; nothing to walk round
                    else if (now.sweep) makeRow(makeButton("Skip this", enabled = now.canSkip) { flow.skip() }, makeButton(if (now.marking) "Tap the hold…" else "Mark a hold") { flow.toggleMarking() })
                    else if (now.holdsOnly) makeRow(makeButton(if (now.side.isEmpty()) "Can't get that side" else "Can't get it from ${now.side}", enabled = now.side.isNotEmpty()) { flow.blockSide() })
                    else null)?.let { buttons.addArrangedSubview(it) }
                // Mark a hold away from Take, as it was easily pressed by mistake there; and once pressed and tapped, easily undone
                listOfNotNull(
                    if (flow.sceneryOn) makeButton(if (now.scenery > 0) "Scenery (more)" else "Scenery") { flow.startScenery()?.let { flow.say(it) } } else null,
                    if (now.gym?.all == true || now.sweep) null else makeButton(if (now.marking) "Tap the hold…" else "Mark a hold") { flow.toggleMarking() },
                    if (now.canUnmark) makeButton("Undo mark") { flow.unmark() } else null).takeIf { it.isNotEmpty() }?.let { buttons.addArrangedSubview(makeRow(*it.toTypedArray())) }
            }
            Phase.SCENERY -> {      // Take: a frame by hand, besides those it takes itself
                val take = makeButton(if (now.waiting) "Hold still…" else "Take", Look.FILLED) { flow.shutter() }
                if (now.splat) { buttons.addArrangedSubview(makeRow(take, leave)); buttons.addArrangedSubview(makeRow(*resize)) }
                else buttons.addArrangedSubview(makeRow(take, makeButton("Back to the rock") { flow.endScenery() }, leave))
            }
            Phase.CENTRE -> buttons.addArrangedSubview(makeRow(*resize, leave))
            else -> buttons.addArrangedSubview(makeRow(leave))
        }
    }

    /** Whether anything's kept: photos, or for the scenery alone, its frames (the turn's panorama's too). */
    private fun kept(now: CaptureUi) = if (now.splat) now.scenery > 0 else now.kept > 0

    private fun leave() {
        val kept = ui.kept
        val any = kept(ui)
        val go = {
            if (any) save(last = true) else app.store.deleteCapture(id)
            dismissViewControllerAnimated(true) {
                // each button holds what it does, which holds this screen, which holds the button: a ring Kotlin's memory can't
                // see round, as part of it is Objective-C's. Taking the buttons away lets the screen, the camera and the mesh go
                for (v in buttons.arrangedSubviews) (v as? UIView)?.removeFromSuperview()
                buttonsFor = ""
                done(if (any) id else null)
            }
        }
        if (!any) go()
        else if (ui.splat) confirm("Finish this capture?", "${ui.scenery} frames of the scenery kept" + (if (ui.done < ui.total) ", with ${ui.total - ui.done} of ${ui.total} directions still to do. What's there is still worth sending." else ".") +
            ui.unplacedSaid(), "Finish", "Carry on") { go() }
        else confirm("Finish this capture?", "$kept photos kept" + (if (ui.lapLeft.isNotEmpty()) ". ${ui.lapLeft}: what's there is still worth sending." else if (ui.map == null && ui.total > 0 && ui.done < ui.total) ", with ${ui.total - ui.done} of ${ui.total} still to do. What's there is still worth sending." else ".") + ui.unplacedSaid(),
            "Finish", "Carry on") { go() }
    }
}
private const val MAP_PT = 96.0         // a lap's map, points a side
private const val SCENERY_QUALITY = 0.85      // JPEG quality of the scenery's frames: a backdrop, not the rock
