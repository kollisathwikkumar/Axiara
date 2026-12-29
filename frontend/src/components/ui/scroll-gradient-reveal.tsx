"use client"

import * as React from "react"
import { useEffect, useRef, useState } from "react"

/**
 * Scroll Gradient Reveal by Cycloto (https://cycloto.com)
 *
 * A scroll-driven "rising hill" gradient. The section starts as one calm
 * solid colour. As you scroll, a soft hill of colour rises from the bottom of
 * the screen: its edge is a smooth blurred band of your gradient colours and
 * its inside is the "after" colour. Drawn with WebGL (with film grain against
 * colour banding). Without WebGL it falls back to a simple colour fade.
 */

type TextPosition = "top-left" | "top-center" | "center" | "bottom-left" | "bottom-center"

export interface ScrollGradientRevealProps {
  beforeColor?: string
  gradient?: string[]
  afterColor?: string
  scrollLength?: number
  waveHeight?: number
  waveWidth?: number
  wavePosition?: number
  softness?: number
  grain?: number
  smoothness?: number
  beforeText?: string
  beforeText2?: string
  beforeTextColor?: string
  beforeTextColor2?: string
  beforePosition?: TextPosition
  afterText?: string
  afterText2?: string
  afterTextColor?: string
  afterTextColor2?: string
  afterPosition?: TextPosition
  fontSize?: number
  tabletFontSize?: number
  phoneFontSize?: number
  fontWeight?: number
  fontFamily?: string
  letterSpacing?: string
  lineHeight?: string | number
  label?: string
  className?: string
  style?: React.CSSProperties
  /** Height of the visual canvas stage in vh (defaults to 100 for full-screen). */
  stageHeightVh?: number
}

const MAX_COLORS = 8

const clamp01 = (v: number) => Math.min(1, Math.max(0, v))
function smooth(a: number, b: number, v: number) {
  const t = clamp01((v - a) / (b - a))
  return t * t * (3 - 2 * t)
}
// Short final hold (6%) so the transition flows straight into #preview without an empty white screen
const revealOf = (raw: number) => clamp01(raw / 0.94)

let colorCtx: CanvasRenderingContext2D | null = null
function toRGB(input: string): [number, number, number] {
  let str = String(input || "#000").trim()
  if (!colorCtx) colorCtx = document.createElement("canvas").getContext("2d")
  if (colorCtx) {
    colorCtx.fillStyle = "#000"
    colorCtx.fillStyle = str
    str = String(colorCtx.fillStyle)
  }
  if (str[0] === "#") {
    const n = parseInt(str.slice(1, 7), 16)
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]
  }
  const nums = str.match(/[\d.]+/g)
  if (nums && nums.length >= 3) return [+nums[0] / 255, +nums[1] / 255, +nums[2] / 255]
  return [0, 0, 0]
}

const VERT = "attribute vec2 aPos; void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }"
const FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uP;
uniform vec3 uCol[${MAX_COLORS}];
uniform float uCount;
uniform float uAmp;
uniform float uWidth;
uniform float uCenter;
uniform float uBand;
uniform float uGrain;
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
vec3 ramp(float t){
  float seg = t * (uCount - 1.0);
  vec3 c = uCol[0];
  for (int i = 1; i < ${MAX_COLORS}; i++) {
    if (float(i) < uCount) {
      float k = clamp(seg - float(i - 1), 0.0, 1.0);
      c = mix(c, uCol[i], k);
    }
  }
  return c;
}
void main(){
  vec2 uv = gl_FragCoord.xy / uRes;
  float p = clamp(uP, 0.0, 1.0);
  float g = clamp(p / 0.5, 0.0, 1.0);
  float grow = 1.0 - (1.0 - g) * (1.0 - g);
  float rise = p * p * (3.0 - 2.0 * p);
  rise = pow(rise, 1.35);
  float aspect = uRes.x / uRes.y;
  float w = uWidth * clamp(1.6 / aspect, 1.0, 1.9);
  float a = (uv.x - uCenter) / max(w, 0.01);
  float bell = exp(-a * a);
  float edge = rise * (1.0 + uBand + 0.02) + uAmp * grow * bell;
  float t = clamp((edge - uv.y) / max(uBand, 0.001), 0.0, 1.0);
  t = t * t * (3.0 - 2.0 * t);
  vec3 col = ramp(t);
  col += (hash(gl_FragCoord.xy + fract(uP * 97.0)) - 0.5) * (uGrain / 255.0);
  gl_FragColor = vec4(col, 1.0);
}
`

interface GLState {
  gl: WebGLRenderingContext
  prog: WebGLProgram
  vs: WebGLShader
  fs: WebGLShader
  buf: WebGLBuffer
  u: Record<string, WebGLUniformLocation | null>
}

function compile(gl: WebGLRenderingContext, type: number, src: string) {
  const sh = gl.createShader(type)
  if (!sh) return null
  gl.shaderSource(sh, src)
  gl.compileShader(sh)
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    gl.deleteShader(sh)
    return null
  }
  return sh
}

function freeGL(
  gl: WebGLRenderingContext,
  p: { prog?: WebGLProgram | null; vs?: WebGLShader | null; fs?: WebGLShader | null; buf?: WebGLBuffer | null }
) {
  if (gl.isContextLost()) return
  gl.useProgram(null)
  if (p.prog) {
    if (p.vs) gl.detachShader(p.prog, p.vs)
    if (p.fs) gl.detachShader(p.prog, p.fs)
    gl.deleteProgram(p.prog)
  }
  if (p.vs) gl.deleteShader(p.vs)
  if (p.fs) gl.deleteShader(p.fs)
  if (p.buf) gl.deleteBuffer(p.buf)
}

function initGL(canvas: HTMLCanvasElement): GLState | null {
  const gl = canvas.getContext("webgl", { antialias: false, alpha: false, premultipliedAlpha: false })
  if (!gl) return null
  const vs = compile(gl, gl.VERTEX_SHADER, VERT)
  const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG)
  const prog = vs && fs ? gl.createProgram() : null
  if (!vs || !fs || !prog) {
    freeGL(gl, { vs, fs, prog })
    return null
  }
  gl.attachShader(prog, vs)
  gl.attachShader(prog, fs)
  gl.linkProgram(prog)
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    freeGL(gl, { vs, fs, prog })
    return null
  }
  gl.useProgram(prog)
  const buf = gl.createBuffer()
  if (!buf) {
    freeGL(gl, { vs, fs, prog })
    return null
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, buf)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
  const loc = gl.getAttribLocation(prog, "aPos")
  gl.enableVertexAttribArray(loc)
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
  const u: Record<string, WebGLUniformLocation | null> = {}
  ;["uRes", "uP", "uCol", "uCount", "uAmp", "uWidth", "uCenter", "uBand", "uGrain"].forEach(
    (n) => (u[n] = gl.getUniformLocation(prog, n))
  )
  return { gl, prog, vs, fs, buf, u }
}

function placement(pos: TextPosition) {
  const isCenter = pos === "center"
  const isTop = pos.startsWith("top")
  const midX = isCenter || pos.endsWith("center")
  const pad = "clamp(20px, 3.5vw, 48px)"
  const style: React.CSSProperties = {
    left: midX ? "50%" : pad,
    right: midX ? "auto" : pad,
    top: isCenter ? "50%" : isTop ? pad : "auto",
    bottom: !isCenter && !isTop ? pad : "auto",
    textAlign: midX ? "center" : "left",
    maxWidth: midX ? "90%" : undefined,
    width: midX ? "max-content" : undefined,
  }
  const base = `translate(${midX ? "-50%" : "0"}, ${isCenter ? "-50%" : "0"})`
  return { style, base }
}

export function ScrollGradientReveal({
  beforeColor = "#200C0D",
  gradient = ["#4A1D1D", "#8B3236", "#C24F58", "#E2A187", "#F2DDD7"],
  afterColor = "#F7F3F2",
  scrollLength = 2.1,
  waveHeight = 0.55,
  waveWidth = 0.42,
  wavePosition = 0.5,
  softness = 0.42,
  grain = 4,
  smoothness = 0.14,
  beforeText = "Models propose.",
  beforeText2 = "Confidence isn’t proof.",
  beforeTextColor = "#F8EDED",
  beforeTextColor2 = "rgba(248, 237, 237, 0.55)",
  beforePosition = "center",
  afterText = "Independent engines",
  afterText2 = "decide what holds.",
  afterTextColor = "#281110",
  afterTextColor2 = "rgba(40, 17, 16, 0.46)",
  afterPosition = "center",
  fontSize = 56,
  tabletFontSize = 46,
  phoneFontSize = 32,
  fontWeight = 500,
  fontFamily,
  letterSpacing = "-0.04em",
  lineHeight = 1.06,
  label = "Scroll gradient reveal",
  className = "",
  style,
  stageHeightVh = 100,
}: ScrollGradientRevealProps) {
  const trackRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const fadeRef = useRef<HTMLDivElement>(null)
  const beforeRef = useRef<HTMLDivElement>(null)
  const afterRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(1200)
  const [noGL, setNoGL] = useState(false)

  const colorList = [beforeColor, ...gradient.filter(Boolean).slice(0, MAX_COLORS - 2), afterColor]
  const colorKey = colorList.join("|")
  const before = placement(beforePosition)
  const after = placement(afterPosition)

  const settings = {
    colorKey,
    colorList,
    waveHeight,
    waveWidth,
    wavePosition,
    softness,
    grain,
    smoothness,
    beforeBase: before.base,
    afterBase: after.base,
  }
  const settingsRef = useRef(settings)
  settingsRef.current = settings
  const redrawRef = useRef<(() => void) | null>(null)
  useEffect(() => {
    if (redrawRef.current) redrawRef.current()
  })

  useEffect(() => {
    const track = trackRef.current
    const stage = stageRef.current
    const canvas = canvasRef.current
    if (!track || !stage || !canvas) return

    let gl = initGL(canvas)
    if (!gl) setNoGL(true)
    let shown = 0
    let target = 0
    let raf = 0
    let visible = true
    let colorsFor = ""
    let colors = new Float32Array(MAX_COLORS * 3)
    const mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null

    const draw = () => {
      const s = settingsRef.current
      const reveal = revealOf(shown)
      if (!gl && fadeRef.current) fadeRef.current.style.opacity = String(reveal)
      if (!gl) return
      if (colorsFor !== s.colorKey) {
        colors = new Float32Array(MAX_COLORS * 3)
        s.colorList.forEach((c, i) => colors.set(toRGB(c), i * 3))
        colorsFor = s.colorKey
      }
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5)
      const w = Math.max(1, Math.round(canvas.clientWidth * dpr))
      const h = Math.max(1, Math.round(canvas.clientHeight * dpr))
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w
        canvas.height = h
      }
      const { gl: c, u } = gl
      c.viewport(0, 0, w, h)
      if (u.uRes) c.uniform2f(u.uRes, w, h)
      if (u.uP) c.uniform1f(u.uP, reveal)
      if (u.uCol) c.uniform3fv(u.uCol, colors)
      if (u.uCount) c.uniform1f(u.uCount, s.colorList.length)
      if (u.uAmp) c.uniform1f(u.uAmp, s.waveHeight)
      if (u.uWidth) c.uniform1f(u.uWidth, s.waveWidth)
      if (u.uCenter) c.uniform1f(u.uCenter, s.wavePosition)
      if (u.uBand) c.uniform1f(u.uBand, Math.max(0.02, s.softness))
      if (u.uGrain) c.uniform1f(u.uGrain, s.grain)
      c.drawArrays(c.TRIANGLES, 0, 3)
    }

    const place = (el: HTMLDivElement | null, base: string, opacity: number, shift: number, blur: number) => {
      if (!el) return
      el.style.opacity = String(opacity)
      el.style.transform = `${base} translateY(${shift}px)`
      el.style.filter = blur > 0.05 ? `blur(${blur}px)` : "none"
    }
    const moveText = () => {
      const s = settingsRef.current
      const reveal = revealOf(shown)
      const out = smooth(0.12, 0.45, reveal)
      const inn = smooth(0.76, 1.0, reveal)
      place(beforeRef.current, s.beforeBase, 1 - out, -out * 24, out * 6)
      place(afterRef.current, s.afterBase, inn, (1 - inn) * 24, (1 - inn) * 6)
    }

    const read = () => {
      const rect = track.getBoundingClientRect()
      if (stageHeightVh < 100) {
        // Compact band mode: animate smoothly as the band travels from bottom to top of the viewport
        const vh = window.innerHeight || 800
        const span = vh + rect.height
        const frac = span > 0 ? clamp01((vh - rect.top) / span) : 0
        // Keep the glowing crimson/terracotta hill crest framed across the band (avoiding solid-white tail)
        target = 0.16 + frac * 0.42
        return
      }
      const total = rect.height - stage.offsetHeight
      target = total > 0 ? clamp01(-rect.top / total) : 0
    }
    const tick = () => {
      raf = 0
      const k = mq && mq.matches ? 1 : 1 - clamp01(settingsRef.current.smoothness) * 0.9
      const diff = target - shown
      shown = Math.abs(diff) < 0.0005 ? target : shown + diff * k
      draw()
      moveText()
      if (shown !== target) raf = requestAnimationFrame(tick)
    }
    const kick = () => {
      if (!visible) return
      read()
      if (!raf) raf = requestAnimationFrame(tick)
    }
    redrawRef.current = () => {
      draw()
      moveText()
    }

    let io: IntersectionObserver | null = null
    if (typeof IntersectionObserver !== "undefined") {
      io = new IntersectionObserver(([e]) => {
        visible = e.isIntersecting
        if (visible) kick()
      })
      io.observe(track)
    }
    let ro: ResizeObserver | null = null
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => {
        setWidth(stage.getBoundingClientRect().width || 1200)
        draw()
        kick()
      })
      ro.observe(stage)
    }
    const onLost = (e: Event) => {
      e.preventDefault()
      gl = null
      setNoGL(true)
    }
    canvas.addEventListener("webglcontextlost", onLost)
    window.addEventListener("scroll", kick, { passive: true })
    window.addEventListener("resize", kick)
    read()
    shown = target
    tick()

    return () => {
      redrawRef.current = null
      window.removeEventListener("scroll", kick)
      window.removeEventListener("resize", kick)
      canvas.removeEventListener("webglcontextlost", onLost)
      if (io) io.disconnect()
      if (ro) ro.disconnect()
      if (raf) cancelAnimationFrame(raf)
      if (gl) freeGL(gl.gl, gl)
      gl = null
    }
  }, [stageHeightVh])

  const size = width >= 1200 ? fontSize : width >= 810 ? tabletFontSize : phoneFontSize
  const textStyle: React.CSSProperties = {
    fontSize: size,
    fontWeight,
    fontFamily,
    letterSpacing,
    lineHeight,
  }
  const showBefore = !!(beforeText || beforeText2)
  const showAfter = !!(afterText || afterText2)

  const isCompact = stageHeightVh < 100

  return (
    <section aria-label={label} className={"relative block w-full " + className} style={style}>
      <div
        ref={trackRef}
        className="relative w-full"
        style={{ height: isCompact ? `${stageHeightVh}vh` : `${Math.max(1.5, scrollLength) * 100}vh` }}
      >
        <div
          ref={stageRef}
          className={
            isCompact
              ? "relative h-full w-full overflow-hidden"
              : "sticky top-0 h-screen w-full overflow-hidden [height:100lvh]"
          }
          style={{ background: beforeColor }}
        >
          <canvas
            ref={canvasRef}
            aria-hidden="true"
            className="absolute inset-0 block h-full w-full"
            style={{ display: noGL ? "none" : "block" }}
          />
          <div
            ref={fadeRef}
            aria-hidden="true"
            className="absolute inset-0"
            style={{ background: afterColor, opacity: 0, display: noGL ? "block" : "none" }}
          />
          {showBefore && (
            <div
              ref={beforeRef}
              className="pointer-events-none absolute will-change-[opacity,transform]"
              style={{ ...before.style, ...textStyle, transform: before.base }}
            >
              {beforeText && <p className="m-0" style={{ color: beforeTextColor }}>{beforeText}</p>}
              {beforeText2 && <p className="m-0" style={{ color: beforeTextColor2 }}>{beforeText2}</p>}
            </div>
          )}
          {showAfter && (
            <div
              ref={afterRef}
              className="pointer-events-none absolute will-change-[opacity,transform]"
              style={{ ...after.style, ...textStyle, transform: after.base, opacity: 0 }}
            >
              {afterText && <p className="m-0" style={{ color: afterTextColor }}>{afterText}</p>}
              {afterText2 && <p className="m-0" style={{ color: afterTextColor2 }}>{afterText2}</p>}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

export default ScrollGradientReveal
