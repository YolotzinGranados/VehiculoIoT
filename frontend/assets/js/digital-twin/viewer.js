// Visor exclusivamente local: no importa servicios REST ni WSS.
export function createTwinViewer(panel) {
  const stage = panel.querySelector('#twin-stage');
  const status = panel.querySelector('#twin-status');
  const fps = panel.querySelector('#twin-fps');
  let renderer, scene, camera, controls, model, observer, raf = 0;
  let active = false, loading = null, disposed = false, frames = 0, sample = 0;
  let home, THREE;
  const url = new URL('../../../models/excavadora-970.glb', import.meta.url);
  function message(value) { status.textContent = value; }
  function resize() {
    if (!renderer || !stage.clientWidth || !stage.clientHeight) return;
    camera.aspect = stage.clientWidth / stage.clientHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(stage.clientWidth, stage.clientHeight, false);
  }
  function reset() {
    if (!home) return;
    camera.position.copy(home.position);
    controls.target.copy(home.target);
    controls.update();
  }
  function frame(now) {
    raf = 0;
    if (!active || disposed || document.hidden || !renderer || !model) return;
    controls.update();
    renderer.render(scene, camera);
    if (!sample) sample = now;
    frames++;
    if (now - sample >= 1000) {
      fps.textContent = String(Math.round(frames * 1000 / (now - sample)));
      frames = 0; sample = now;
    }
    raf = requestAnimationFrame(frame);
  }
  function pause() {
    cancelAnimationFrame(raf); raf = 0; frames = 0; sample = 0;
    fps.textContent = '—';
  }
  function resume() {
    if (active && !disposed && !document.hidden && model && !raf) {
      resize(); raf = requestAnimationFrame(frame);
    }
  }
  function releaseScene() {
    pause();
    observer?.disconnect(); observer = null;
    controls?.dispose(); controls = null;
    const geometries = new Set(), materials = new Set(), textures = new Set();
    scene?.traverse(object => {
      if (object.geometry) geometries.add(object.geometry);
      for (const material of [].concat(object.material || [])) {
        materials.add(material);
        for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
      }
    });
    textures.forEach(t => t.dispose());
    materials.forEach(m => m.dispose());
    geometries.forEach(g => g.dispose());
    renderer?.dispose(); renderer?.domElement.remove();
    renderer = scene = camera = model = home = null;
  }
  async function load() {
    message('Cargando modelo 3D…');
    try {
      const [three, loaderModule, orbitModule] = await Promise.all([
        import('three'), import('three/addons/loaders/GLTFLoader.js'),
        import('three/addons/controls/OrbitControls.js')
      ]);
      if (disposed) return;
      THREE = three;
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.domElement.setAttribute('aria-label', 'Visor tridimensional de la excavadora 970 TOP');
      stage.append(renderer.domElement);
      scene = new THREE.Scene(); scene.background = new THREE.Color(0xe6e9ed);
      camera = new THREE.PerspectiveCamera(42, 1, 0.01, 100);
      controls = new orbitModule.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true; controls.minDistance = 0.4; controls.maxDistance = 12;
      scene.add(new THREE.HemisphereLight(0xffffff, 0x68717b, 2.1));
      const light = new THREE.DirectionalLight(0xffffff, 2.8);
      light.position.set(3, 5, 4); light.castShadow = true;
      light.shadow.mapSize.set(1024, 1024);
      Object.assign(light.shadow.camera, {left:-3,right:3,top:3,bottom:-3,near:0.1,far:15});
      light.shadow.normalBias = 0.015; scene.add(light);
      const ground = new THREE.Mesh(new THREE.PlaneGeometry(30,30),
        new THREE.MeshStandardMaterial({color:0xc9cdd2, roughness:1}));
      ground.rotation.x = -Math.PI/2; ground.position.y = -0.003;
      ground.receiveShadow = true; scene.add(ground);
      observer = new ResizeObserver(resize); observer.observe(stage);
      const gltf = await new loaderModule.GLTFLoader().loadAsync(url.href);
      if (disposed) {
        gltf.scene.traverse(o => {o.geometry?.dispose(); for(const m of [].concat(o.material||[])){ for(const v of Object.values(m)) if(v?.isTexture)v.dispose(); m.dispose(); }});
        return;
      }
      const root = gltf.scene;
      const lights = []; root.traverse(o => { if (o.isLight) lights.push(o); });
      lights.forEach(o => o.removeFromParent());
      const box = new THREE.Box3().setFromObject(root);
      const size = box.getSize(new THREE.Vector3());
      const extent = Math.max(size.x,size.y,size.z);
      if (!Number.isFinite(extent) || extent <= 0) throw new Error('Geometría vacía');
      // Normalización exclusivamente visual; no constituye escala física.
      const wrapper = new THREE.Group(); wrapper.add(root);
      wrapper.scale.setScalar(2 / extent);
      wrapper.updateMatrixWorld(true);
      const normalized = new THREE.Box3().setFromObject(wrapper);
      const center = normalized.getCenter(new THREE.Vector3());
      wrapper.position.set(-center.x,-normalized.min.y,-center.z);
      root.traverse(o => { if(o.isMesh){o.castShadow=true;o.receiveShadow=true;} });
      scene.add(wrapper); model = wrapper;
      const target = new THREE.Vector3(0, (normalized.max.y-normalized.min.y)/2, 0);
      home = {target,position:target.clone().add(new THREE.Vector3(3,2,3))};
      reset(); resize();
      message('Modelo cargado · visualización local · escala física sin validar');
      resume();
    } catch(error) {
      if (!disposed) { releaseScene(); message('No se pudo cargar el visor: ' + (error?.message || 'error desconocido') + '. Verifica WebGL, conexión y archivo GLB.'); }
    }
  }
  const abort = new AbortController(), options = {signal:abort.signal};
  panel.querySelector('#twin-reset').addEventListener('click', reset, options);
  panel.querySelector('#twin-retry').addEventListener('click', () => {if(active && !model && !loading) start();}, options);
  panel.querySelector('#twin-fullscreen').addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (stage.requestFullscreen) await stage.requestFullscreen();
      else if (stage.webkitRequestFullscreen) stage.webkitRequestFullscreen();
      else message('Pantalla completa no disponible en este navegador.');
    } catch { message('No se pudo activar la pantalla completa.'); }
  }, options);
  document.addEventListener('visibilitychange', () => document.hidden ? pause() : resume(), options);
  function start() {
    active = true;
    if (model) resume();
    else if (!loading && !disposed) loading = load().finally(() => {loading=null;});
  }
  return {
    start, stop(){active=false;pause();},
    destroy(){disposed=true;active=false;abort.abort();releaseScene();}
  };
}
