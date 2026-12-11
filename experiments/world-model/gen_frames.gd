extends SceneTree
## Renders short head-movement sequences in the four SeeSaw rooms: frame_0, action_1, frame_1, ...
## Run (from godot/, after one `godot --headless --path . --import`): xvfb-run -a godot --path . --script "$PWD/../experiments/world-model/gen_frames.gd" -- <out dir> <sequences per room> <steps>
const SIZE := Vector2i(224, 224)

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var out: String = args[0]
	var n_seq := int(args[1])
	var steps := int(args[2])
	DirAccess.make_dir_recursive_absolute(out)
	var rng := RandomNumberGenerator.new()
	rng.seed = 7
	var vp := SubViewport.new()
	vp.size = SIZE
	vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(vp)
	var meta: Array = []
	for scenario in SeeSawSceneBuilder.NAMES:
		var demo: SeeSawDemoWorld = load("res://scenes/DemoWorld.tscn").instantiate()
		demo.scenario = scenario
		vp.add_child(demo)
		var cam := Camera3D.new()
		cam.fov = 70.0
		demo.add_child(cam)
		cam.current = true
		for _i in range(10):
			await process_frame
		for s in range(n_seq):
			var yaw := demo.start_yaw_deg + rng.randf_range(-60.0, 60.0)
			var pitch := rng.randf_range(-10.0, 5.0)
			var pos: Vector3 = demo.start_position + Vector3(rng.randf_range(-0.4, 0.4), 0.0, rng.randf_range(-0.4, 0.4))
			var frames: Array = []
			var actions: Array = []
			for t in range(steps + 1):
				if t > 0:
					var dyaw := rng.randf_range(-12.0, 12.0)
					var dpitch := rng.randf_range(-4.0, 4.0)
					var fwd := rng.randf_range(-0.1, 0.15)
					var basis := Basis.from_euler(Vector3(0.0, deg_to_rad(yaw), 0.0))
					pos += basis * Vector3(0, 0, -fwd)
					yaw += dyaw
					pitch = clampf(pitch + dpitch, -20.0, 15.0)
					actions.append([dyaw, dpitch, fwd])
				cam.global_transform = Transform3D(Basis.from_euler(Vector3(deg_to_rad(pitch), deg_to_rad(yaw), 0.0)), pos)
				for _i in range(3):
					await process_frame
				await RenderingServer.frame_post_draw
				var name := "%s_%03d_%d.png" % [scenario, s, t]
				vp.get_texture().get_image().save_png(out.path_join(name))
				frames.append(name)
			meta.append({"scene": scenario, "seq": s, "frames": frames, "actions": actions})
		demo.queue_free()
		await process_frame
	var f := FileAccess.open(out.path_join("meta.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(meta))
	f.close()
	print("done: %d sequences" % meta.size())
	quit(0)
