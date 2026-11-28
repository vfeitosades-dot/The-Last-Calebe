extends Node3D

const MODEL = preload("res://assets/rigged.glb")
const WALK := 1.45
const RUN := 3.8
const GRAVITY := 9.8
var body: CharacterBody3D
var visual: Node3D
var cam: Camera3D
var anim: AnimationPlayer
var skeleton: Skeleton3D
var camera_yaw := 0.0
var pitch := 0.24
var facing := 0.0
var current := ""
var turn_timer := 0.0
var info: Label
var ready_ok := false

func _ready() -> void:
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.38,0.46,0.55)
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.80,0.85,0.96)
	env.ambient_light_energy = 0.65
	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)
	var light := DirectionalLight3D.new()
	light.rotation_degrees = Vector3(-55,-35,0)
	light.light_energy = 1.1
	light.shadow_enabled = false
	add_child(light)
	var floor_body := StaticBody3D.new()
	add_child(floor_body)
	floor_body.position.y = -0.15
	var floor_mesh := MeshInstance3D.new()
	var box := BoxMesh.new()
	box.size = Vector3(70,0.3,70)
	floor_mesh.mesh = box
	var mat := StandardMaterial3D.new()
	mat.albedo_color = Color(0.37,0.39,0.41)
	mat.roughness = 1.0
	floor_mesh.material_override = mat
	floor_body.add_child(floor_mesh)
	var fc := CollisionShape3D.new()
	var fs := BoxShape3D.new()
	fs.size = box.size
	fc.shape = fs
	floor_body.add_child(fc)
	body = CharacterBody3D.new()
	body.floor_snap_length = 0.25
	add_child(body)
	body.position = Vector3(0,0.03,0)
	var c := CollisionShape3D.new()
	var cap := CapsuleShape3D.new()
	cap.radius = 0.25
	cap.height = 1.70
	c.shape = cap
	c.position.y = 0.85
	body.add_child(c)
	visual = MODEL.instantiate() as Node3D
	body.add_child(visual)
	anim = find_animation(visual)
	skeleton = find_skeleton(visual)
	cam = Camera3D.new()
	cam.fov = 62
	cam.near = 0.05
	add_child(cam)
	cam.current = true
	var ui := CanvasLayer.new()
	add_child(ui)
	info = Label.new()
	info.position = Vector2(16,14)
	info.text = "WASD  mover | SHIFT  correr | ESPAÇO  pular | MOUSE  câmera | ESC  liberar mouse"
	info.add_theme_font_size_override("font_size",16)
	info.add_theme_color_override("font_shadow_color",Color.BLACK)
	ui.add_child(info)
	var valid := anim != null and skeleton != null and skeleton.get_bone_count() >= 22
	var expected := ["idle","walking","running","jump","left_strafe_walking","right_strafe_walking","left_strafe","right_strafe","left_turn","right_turn","left_turn_90","right_turn_90"]
	if valid:
		for clip in expected:
			if not anim.has_animation(clip):
				push_error("Missing clip: "+clip)
				valid = false
			else:
				var a := anim.get_animation(clip)
				if a.length <= 0 or a.get_track_count() < 20:
					valid = false
				a.loop_mode = Animation.LOOP_NONE if clip.contains("turn") or clip == "jump" else Animation.LOOP_LINEAR
	ready_ok = valid
	if not valid:
		push_error("Rig validation failed")
		get_tree().quit(2)
		return
	play_clip("idle")
	update_camera(1.0)
	if "--smoke-test" in OS.get_cmdline_user_args():
		for clip in expected:
			anim.play(clip,0.0)
			anim.advance(0.0)
			anim.seek(anim.get_animation(clip).length * 0.5,true)
			skeleton.force_update_all_bone_transforms()
			for i in skeleton.get_bone_count():
				var pose := skeleton.get_bone_global_pose(i)
				if not pose.origin.is_finite() or not pose.basis.is_finite() or absf(pose.basis.determinant()-1.0)>0.12:
					push_error("Invalid skeletal transform: "+clip)
					get_tree().quit(3)
					return
		print("SMOKE_OK: 22+ bones, 12 clips, finite rigid bone transforms")
		get_tree().quit(0)
		return
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func find_animation(n: Node) -> AnimationPlayer:
	if n is AnimationPlayer:
		return n
	for c in n.get_children():
		var a := find_animation(c)
		if a != null:
			return a
	return null

func find_skeleton(n: Node) -> Skeleton3D:
	if n is Skeleton3D:
		return n
	for c in n.get_children():
		var s := find_skeleton(c)
		if s != null:
			return s
	return null

func play_clip(clip: String, speed: float = 1.0) -> void:
	var key := clip + ("_reverse" if speed < 0 else "")
	if current == key:
		return
	current = key
	anim.play(clip,0.18,speed,speed < 0)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo and event.keycode == KEY_ESCAPE:
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED else Input.MOUSE_MODE_CAPTURED
	if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT and Input.mouse_mode == Input.MOUSE_MODE_VISIBLE:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		camera_yaw -= event.relative.x*0.003
		pitch = clampf(pitch+event.relative.y*0.002,-0.15,0.65)

func _physics_process(dt: float) -> void:
	if not ready_ok:
		return
	var ix := float(Input.is_physical_key_pressed(KEY_D))-float(Input.is_physical_key_pressed(KEY_A))
	var iz := float(Input.is_physical_key_pressed(KEY_W))-float(Input.is_physical_key_pressed(KEY_S))
	var axis := Vector2(ix,iz).limit_length(1.0)
	var moving := axis.length()>0.1
	var fast := Input.is_physical_key_pressed(KEY_SHIFT)
	var fwd := Vector3(sin(camera_yaw),0,cos(camera_yaw))
	var right := Vector3(-cos(camera_yaw),0,sin(camera_yaw))
	var desired := (right*axis.x+fwd*axis.y)*(RUN if fast else WALK)
	var accel := 16.0 if moving else 20.0
	body.velocity.x = move_toward(body.velocity.x,desired.x,accel*dt)
	body.velocity.z = move_toward(body.velocity.z,desired.z,accel*dt)
	var grounded := body.is_on_floor()
	if grounded and Input.is_physical_key_pressed(KEY_SPACE):
		body.velocity.y = 4.2
		grounded = false
		play_clip("jump")
	elif not grounded:
		body.velocity.y -= GRAVITY*dt
	else:
		body.velocity.y = -0.15
	body.move_and_slide()
	turn_timer = maxf(0.0,turn_timer-dt)
	var diff := wrapf(camera_yaw-facing,-PI,PI)
	if moving:
		facing = lerp_angle(facing,camera_yaw,1.0-exp(-12.0*dt))
		turn_timer = 0.0
	elif grounded and turn_timer<=0.0 and absf(diff)>0.62:
		var dir := "left" if diff>0 else "right"
		var clip := dir+"_turn_90" if absf(diff)>1.1 else dir+"_turn"
		play_clip(clip)
		turn_timer = anim.get_animation(clip).length
	if not moving and turn_timer>0:
		facing = lerp_angle(facing,camera_yaw,1.0-exp(-6.0*dt))
	visual.rotation.y = facing
	if not body.is_on_floor():
		play_clip("jump")
	elif moving:
		if absf(axis.x)>absf(axis.y)*0.8:
			var side := "right" if axis.x>0 else "left"
			play_clip(side+"_strafe" if fast else side+"_strafe_walking")
		elif axis.y<0:
			play_clip("walking",-1.0)
		else:
			play_clip("running" if fast else "walking")
	elif turn_timer<=0:
		play_clip("idle")
	update_camera(dt)

func update_camera(dt: float) -> void:
	var fwd := Vector3(sin(camera_yaw),0,cos(camera_yaw))
	var target := body.position+Vector3(0,1.05,0)
	var position_wanted := target-fwd*(3.3*cos(pitch))+Vector3(0,1.0+3.3*sin(pitch),0)
	cam.global_position = position_wanted if dt>=1.0 else cam.global_position.lerp(position_wanted,1.0-exp(-18.0*dt))
	cam.look_at(target,Vector3.UP)
