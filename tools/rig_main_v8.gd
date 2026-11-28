extends Node3D

const MODEL = preload("res://assets/rigged.glb")
const LOOPS = preload("res://animation_loops.gd").DATA
var preview_panel: PanelContainer
var clip_picker: OptionButton
var preview_active := false
var preview_name := ""
var use_new_locomotion := false
const WALK := 1.45
const RUN := 3.8
const GRAVITY := 9.8
var space_held := false
var jump_active := false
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
	build_world()
	body = CharacterBody3D.new()
	body.floor_snap_length = 0.18
	body.collision_layer = 2
	body.collision_mask = 1
	body.floor_max_angle = deg_to_rad(45.0)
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
	cam.fov = 60
	cam.near = 0.05
	add_child(cam)
	cam.current = true
	var ui := CanvasLayer.new()
	add_child(ui)
	info = Label.new()
	info.position = Vector2(16,14)
	info.text = "THE LAST CALEBE  /  CAMPO DE TESTE\nWASD  mover    SHIFT  correr    ESPAÇO  pular    MOUSE  câmera    ESC  cursor"
	info.add_theme_font_size_override("font_size",15)
	info.add_theme_constant_override("shadow_offset_x",1)
	info.add_theme_constant_override("shadow_offset_y",2)
	info.add_theme_color_override("font_shadow_color",Color.BLACK)
	ui.add_child(info)
	info.text += "\nF1  biblioteca de animações    F2  alternar pack de locomoção"
	build_preview(ui)
	var valid := anim != null and skeleton != null and skeleton.get_bone_count() >= 22
	var expected := LOOPS.keys()
	if expected.size() != 166:
		valid = false
	if valid:
		for clip in expected:
			if not anim.has_animation(clip):
				push_error("Missing clip: "+clip)
				valid = false
			else:
				var a := anim.get_animation(clip)
				if a.length <= 0 or a.get_track_count() < 20:
					valid = false
				a.loop_mode = Animation.LOOP_LINEAR if LOOPS[clip] else Animation.LOOP_NONE
				if String(clip).begins_with("F_"):
					clip_picker.add_item(String(clip).trim_prefix("F_"))
					clip_picker.set_item_metadata(clip_picker.item_count-1,clip)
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
			for fraction in [0.0,0.25,0.5,0.75,0.99]:
				anim.seek(anim.get_animation(clip).length * fraction,true)
				skeleton.force_update_all_bone_transforms()
				for i in skeleton.get_bone_count():
					var pose := skeleton.get_bone_global_pose(i)
					if not pose.origin.is_finite() or not pose.basis.is_finite() or absf(pose.basis.determinant()-1.0)>0.12:
						push_error("Invalid skeletal transform: "+clip)
						get_tree().quit(3)
						return
		print("SMOKE_OK: 22+ bones, 166 clips validated")
		get_tree().quit(0)
		return
	if "--capture-poses" in OS.get_cmdline_user_args():
		set_physics_process(false)
		await capture_poses(["idle","walking","running","jump","F_Idle_Relaxed","F_Walk_Forward","F_Run_Forward","F_Jump_InPlace","F_Wave_R","F_Sit_Idle","F_Crouch_Idle","F_Turn_Left_90"])
		return
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func build_preview(ui: CanvasLayer) -> void:
	preview_panel = PanelContainer.new()
	preview_panel.position = Vector2(16,85)
	preview_panel.custom_minimum_size = Vector2(320,0)
	ui.add_child(preview_panel)
	var layout := VBoxContainer.new()
	preview_panel.add_child(layout)
	var title := Label.new()
	title.text = "BIBLIOTECA • 154 NOVOS CLIPES"
	layout.add_child(title)
	clip_picker = OptionButton.new()
	clip_picker.custom_minimum_size.x = 300
	layout.add_child(clip_picker)
	var play := Button.new()
	play.text = "Reproduzir animação"
	layout.add_child(play)
	play.pressed.connect(func():
		if clip_picker.selected >= 0:
			preview_name = String(clip_picker.get_item_metadata(clip_picker.selected))
			preview_active = true
			current = ""
			play_clip(preview_name)
	)
	var close := Button.new()
	close.text = "Voltar ao jogo"
	layout.add_child(close)
	close.pressed.connect(toggle_preview)
	preview_panel.hide()

func toggle_preview() -> void:
	preview_panel.visible = not preview_panel.visible
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE if preview_panel.visible else Input.MOUSE_MODE_CAPTURED
	if preview_panel.visible:
		preview_active = true
		preview_name = "F_Idle_Relaxed"
		current = ""
		play_clip(preview_name)
	else:
		preview_active = false
		current = ""
		play_clip("idle")

func capture_poses(clips: Array) -> void:
	var directory := OS.get_environment("POSE_DIR")
	if directory.is_empty():
		directory = ProjectSettings.globalize_path("user://poses")
	DirAccess.make_dir_recursive_absolute(directory)
	cam.global_position = Vector3(0.0,1.15,3.25)
	cam.look_at(Vector3(0,0.92,0))
	for clip in clips:
		anim.play(clip,0.0)
		anim.advance(0.0)
		anim.seek(anim.get_animation(clip).length*0.38,true)
		anim.pause()
		await get_tree().process_frame
		await RenderingServer.frame_post_draw
		var image := get_viewport().get_texture().get_image()
		if image != null and not image.is_empty():
			image.save_png(directory.path_join(clip+".png"))
	print("POSE_CAPTURES_DONE")
	get_tree().quit()

func material(color: Color, roughness: float = 1.0) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = color
	m.roughness = roughness
	return m

func block(pos: Vector3, size: Vector3, m: Material, solid: bool = true) -> Node3D:
	var node: Node3D
	if solid:
		node = StaticBody3D.new()
	else:
		node = Node3D.new()
	add_child(node)
	node.position = pos
	var mesh := BoxMesh.new()
	mesh.size = size
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	instance.material_override = m
	node.add_child(instance)
	if solid:
		var shape := BoxShape3D.new()
		shape.size = size
		var collision := CollisionShape3D.new()
		collision.shape = shape
		node.add_child(collision)
	return node

func build_world() -> void:
	var env := Environment.new()
	env.background_mode = Environment.BG_SKY
	var sky := Sky.new()
	var sky_mat := ProceduralSkyMaterial.new()
	sky_mat.sky_top_color = Color(0.22,0.43,0.66)
	sky_mat.sky_horizon_color = Color(0.77,0.85,0.93)
	sky_mat.ground_horizon_color = Color(0.63,0.68,0.65)
	sky_mat.ground_bottom_color = Color(0.30,0.36,0.31)
	sky.sky_material = sky_mat
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.78,0.84,0.92)
	env.ambient_light_energy = 0.72
	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-48,-35,0)
	sun.light_color = Color(1.0,0.93,0.81)
	sun.light_energy = 1.15
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 35.0
	add_child(sun)
	var concrete := material(Color(0.45,0.48,0.48))
	var grass := material(Color(0.25,0.37,0.24))
	var asphalt := material(Color(0.19,0.22,0.24))
	var paint := material(Color(0.84,0.85,0.79))
	var curb := material(Color(0.65,0.66,0.62))
	var dark := material(Color(0.16,0.20,0.22))
	var wood := material(Color(0.37,0.24,0.15))
	# One continuous collision surface; details are flush and never create tiny bumps.
	block(Vector3(0,-0.18,0),Vector3(80,0.36,80),grass)
	block(Vector3(0,-0.019,0),Vector3(30,0.04,30),concrete,false)
	for k in range(-7,8):
		block(Vector3(k*2.0,0.003,0),Vector3(0.018,0.002,30),curb,false)
		block(Vector3(0,0.004,k*2.0),Vector3(30,0.002,0.018),curb,false)
	# Marked running lane, with safe level surface.
	block(Vector3(0,0.001,-11),Vector3(29,0.004,5),asphalt,false)
	for x in range(-12,13,4):
		block(Vector3(x,0.005,-11),Vector3(2.1,0.002,0.06),paint,false)
	for z in [-13.35,-8.65]:
		block(Vector3(0,0.005,z),Vector3(29,0.002,0.07),paint,false)
	# Low boundaries, benches and practical scale references around the plaza.
	for side in [-1.0,1.0]:
		block(Vector3(side*15.1,0.17,0),Vector3(0.24,0.34,30),curb)
		block(Vector3(0,0.17,side*15.1),Vector3(30,0.34,0.24),curb)
		for z in [-5.0,5.0]:
			block(Vector3(side*13.3,0.43,z),Vector3(0.52,0.12,2.5),wood)
			for off in [-0.9,0.9]:
				block(Vector3(side*13.3,0.2,z+off),Vector3(0.36,0.4,0.14),dark)
	# Simple trees outside the movement area, with no high-poly assets.
	var leaf := material(Color(0.24,0.40,0.24))
	for x in [-19.0,-12.0,-6.0,0.0,6.0,12.0,19.0]:
		for z in [-19.0,19.0]:
			block(Vector3(x,1.3,z),Vector3(0.24,2.6,0.24),wood)
			var crown := MeshInstance3D.new()
			var sphere := SphereMesh.new()
			sphere.radius = 1.3
			sphere.height = 2.5
			sphere.radial_segments = 12
			sphere.rings = 5
			crown.mesh = sphere
			crown.material_override = leaf
			add_child(crown)
			crown.position = Vector3(x,3.2,z)
	# A small training platform (solid, without overlapping physics shapes).
	block(Vector3(-10,0.12,6.2),Vector3(3.6,0.24,1.4),curb)
	block(Vector3(-10,0.25,7.7),Vector3(3.6,0.50,1.6),dark)
	var sign := Label3D.new()
	sign.text = "CALEBE  /  LOCOMOTION LAB"
	sign.font_size = 48
	sign.pixel_size = 0.012
	sign.outline_size = 5
	sign.modulate = Color(0.94,0.96,0.97)
	sign.position = Vector3(0,1.7,13.9)
	sign.rotation_degrees.y = 180
	add_child(sign)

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
	var previous := String(anim.current_animation)
	var phase := 0.0
	var gait := ["walking","running","left_strafe_walking","right_strafe_walking","left_strafe","right_strafe"]
	var keep_phase := previous in gait and clip in gait
	if keep_phase:
		phase = fposmod(anim.current_animation_position / maxf(anim.current_animation_length,0.001),1.0)
	current = key
	anim.play(clip,0.14 if keep_phase else 0.20,speed,speed < 0)
	if keep_phase:
		anim.seek(phase*anim.get_animation(clip).length,false)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_F1:
			toggle_preview()
			return
		if event.keycode == KEY_F2:
			use_new_locomotion = not use_new_locomotion
			current = ""
			return
	if preview_panel.visible:
		return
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
	if preview_active:
		body.velocity.x = 0.0
		body.velocity.z = 0.0
		body.velocity.y = -0.15 if body.is_on_floor() else body.velocity.y-GRAVITY*dt
		body.move_and_slide()
		update_camera(dt)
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
	var space := Input.is_physical_key_pressed(KEY_SPACE)
	if grounded and space and not space_held:
		body.velocity.y = 4.35
		grounded = false
		jump_active = true
		play_clip("F_Jump_InPlace" if use_new_locomotion else "jump",1.25 if use_new_locomotion else 2.25)
	elif not grounded:
		body.velocity.y -= GRAVITY*dt
	else:
		body.velocity.y = -0.15
	space_held = space
	body.move_and_slide()
	if body.is_on_floor():
		jump_active = false
	if body.position.y < -8.0 or absf(body.position.x)>38 or absf(body.position.z)>38:
		body.position = Vector3(0,0.05,0)
		body.velocity = Vector3.ZERO
	turn_timer = maxf(0.0,turn_timer-dt)
	var diff := wrapf(camera_yaw-facing,-PI,PI)
	if moving:
		facing = lerp_angle(facing,camera_yaw,1.0-exp(-12.0*dt))
		turn_timer = 0.0
	elif grounded and turn_timer<=0.0 and absf(diff)>0.72:
		var dir := "left" if diff>0 else "right"
		var clip := dir+"_turn_90" if absf(diff)>1.1 else dir+"_turn"
		play_clip(clip)
		turn_timer = anim.get_animation(clip).length
	if not moving and turn_timer>0:
		facing = lerp_angle(facing,camera_yaw,1.0-exp(-6.0*dt))
	visual.rotation.y = facing
	if not body.is_on_floor():
		if not jump_active:
			play_clip("jump",2.25)
	elif moving:
		if use_new_locomotion:
			var direction := "Forward" if axis.y>=0.0 else "Backward"
			if absf(axis.x)>0.3:
				var side_name := "Right" if axis.x>0.0 else "Left"
				if absf(axis.y)<0.3:
					direction = side_name
				else:
					direction = ("Forward" if axis.y>0 else "Back")+side_name
			play_clip(("F_Run_" if fast else "F_Walk_")+direction)
		elif absf(axis.x)>absf(axis.y)*0.8:
			var side := "right" if axis.x>0 else "left"
			play_clip(side+"_strafe" if fast else side+"_strafe_walking")
		elif axis.y<0:
			play_clip("walking",-1.0)
		else:
			play_clip("running" if fast else "walking")
	elif turn_timer<=0:
		play_clip("F_Idle_Relaxed" if use_new_locomotion else "idle")
	update_camera(dt)

func update_camera(dt: float) -> void:
	var fwd := Vector3(sin(camera_yaw),0,cos(camera_yaw))
	var target := body.position+Vector3(0,1.05,0)
	var position_wanted := target-fwd*(3.3*cos(pitch))+Vector3(0,0.55+3.3*sin(pitch),0)
	if dt<1.0:
		var query := PhysicsRayQueryParameters3D.create(target,position_wanted,1)
		query.exclude = [body.get_rid()]
		var hit := get_world_3d().direct_space_state.intersect_ray(query)
		if not hit.is_empty():
			var hit_pos: Vector3 = hit["position"]
			position_wanted = hit_pos+(target-hit_pos).normalized()*0.15
	cam.global_position = position_wanted if dt>=1.0 else cam.global_position.lerp(position_wanted,1.0-exp(-18.0*dt))
	cam.look_at(target,Vector3.UP)
