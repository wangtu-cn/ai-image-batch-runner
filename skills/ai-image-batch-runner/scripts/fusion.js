// Browser-only composition. All distances below are relative to the delivered image.
const Fusion = (() => {
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function surface(w, h) {
    const el = document.createElement('canvas');
    el.width = w;
    el.height = h;
    return el.getContext('2d', {willReadFrequently:true});
  }

  // Find a continuous horizontal transition under the intended footprint.
  // Reject isolated edges and closely competing candidates (e.g. steps or shelves).
  function inspect(img, center, width) {
    const W = 200, H = 320;
    const ctx = surface(W, H);
    ctx.drawImage(img, 0, 0, W, H);
    const rgb = ctx.getImageData(0, 0, W, H).data;
    const mid = center * W / 100;
    const r = Math.max(30, width * W / 200);
    const x0 = Math.max(0, Math.floor(mid-r)), x1 = Math.min(W, Math.ceil(mid+r));
    const lines = [];
    const row = y => {
      const result=[0,0,0];
      for(let x=x0;x<x1;x++) for(let c=0;c<3;c++) result[c]+=rgb[4*(y*W+x)+c]/(x1-x0);
      return result;
    };
    for (let y = Math.floor(H*.47); y < H*.87; y++) {
      let votes = 0, weight = 0;
      for (let x=x0; x<x1; x++) {
        const k = 4*((y-2)*W+x);
        let contrast = 0;
        for (let c=0; c<3; c++) contrast += Math.abs(rgb[k+c]-rgb[k+c+12*W]);
        if (contrast > 42) votes++;
        weight += Math.min(contrast/3, 60);
      }
      if (votes < (x1-x0)*.65) continue;
      // A tabletop must continue below the boundary. Reject water, narrow rails
      // and ledges which change colour again within the next few rows.
      const start=row(y+4);
      // If the field above a thin stripe resumes immediately below it,
      // the stripe itself is not the beginning of the supporting surface.
      const prior=row(y-19);
      if(start.every((v,c)=>Math.abs(v-prior[c])<10)) continue;
      let variation=0;
      for(let j=7;j<=31;j+=3){
        const next=row(y+j);
        variation=Math.max(variation,...next.map((v,c)=>Math.abs(v-start[c])));
      }
      if (variation<30) lines.push({y:y/H, score:weight/(x1-x0)/(1+variation/15)});
    }
    lines.sort((a,b)=>b.score-a.score);
    const best = lines[0];
    const ambiguous = best && lines.some(l=>Math.abs(l.y-best.y)>.04 && l.score>best.score*.8);
    const edge = best && !ambiguous ? best.y : null;
    function mean(left, right, top, bottom) {
      const sums = [0,0,0];
      let n=0;
      for (let y=Math.floor(top*H); y<bottom*H; y++) {
        for (let x=Math.floor(left*W); x<right*W; x++) {
          const k=4*(y*W+x);
          for(let c=0; c<3; c++) sums[c]+=rgb[k+c];
          n++;
        }
      }
      return sums.map(v=>v/n);
    }
    const light = side => {
      const [r,g,b]=mean(side,side+.36,.15,.6);
      return r*.3+g*.6+b*.1;
    };
    const surfaceLight = x => mean(x,x+.3,top,Math.min(.97,top+.1)).reduce((a,b)=>a+b)/3;
    const top = edge===null ? .76 : edge+.015;
    const side = clamp((light(0)-light(.64))/46+(surfaceLight(0)-surfaceLight(.7))/29,-1,1);
    const floor = mean(x0/W,x1/W,top,Math.min(.97,top+.105));
    const sky = mean(.1,.9,.25,.57);
    const tint = floor.map((v,i)=>v*.58+sky[i]*.42);
    const avg = (tint[0]+tint[1]+tint[2])/3;
    return {edge,side,tint:tint.map(v=>clamp((v-avg)/60,-1,1)), level:avg};
  }

  // Work only on the cutout. Keep lettering and calibrated colour patches untouched.
  function finish(ctx, source, regions, light, polygon) {
    const w=ctx.canvas.width, h=ctx.canvas.height;
    const frame=ctx.getImageData(0,0,w,h), data=frame.data;
    const boxes=regions.map(([x,y,right,bottom])=>[
      (x*source.layer.width/1000-source.x)*w/source.w,
      (y*source.layer.height/1000-source.y)*h/source.h,
      (right*source.layer.width/1000-source.x)*w/source.w,
      (bottom*source.layer.height/1000-source.y)*h/source.h
    ]);
    const feather=Math.max(2, Math.min(w,h)*.045);
    const gain=clamp((light.level-160)/480,-.12,.09);
    const alpha = new Uint8Array(w*h);
    // Suppress narrow neutral fringes on dark objects clipped from a light backdrop.
    // Only inspect the first pixel against transparency, sampling inward, never across holes.
    const limit = Math.min(4, Math.ceil(Math.min(w,h)*.0025));
    const inward = (x,y,i) => {
      const dx=(x<w-1 ? alpha[i+1] : 0) - (x ? alpha[i-1] : 0);
      const dy=(y<h-1 ? alpha[i+w] : 0) - (y ? alpha[i-w] : 0);
      if(Math.max(Math.abs(dx),Math.abs(dy))<120) return -1;
      const offset=Math.abs(dx)>Math.abs(dy) ? Math.sign(dx) : w*Math.sign(dy);
      for(let j=1;j<=limit;j++) {
        const index=i+j*offset;
        if(index<0 || index>=alpha.length || alpha[index]<230 ||
           (Math.abs(offset)===1 && Math.floor(index/w)!==y)) return -1;
      }
      return 4*(i+limit*offset);
    };
    for (let i=0; i<alpha.length; i++) alpha[i]=data[i*4+3];
    for(let y=0; y<h; y++) for(let x=0; x<w; x++) {
      const i=y*w+x, k=i*4;
      if (!alpha[i]) continue;
      let strength=1;
      for(const [l,t,r,b] of boxes) {
        const dist=Math.max(l-x,x-r,t-y,y-b);
        strength=Math.min(strength,clamp((dist-1)/feather,0,1));
      }
      if(!strength) continue;
      // Light antialiasing inside a traced edge. Do not erode soft PNG transparency.
      if(polygon && alpha[i]>210) {
        const neighbors=(x?alpha[i-1]:0)+(x<w-1?alpha[i+1]:0)+(y?alpha[i-w]:0)+(y<h-1?alpha[i+w]:0);
        data[k+3]*=1-.56*strength*Math.max(0,1-neighbors/1020);
        if(neighbors<913 && Math.min(data[k],data[k+1],data[k+2])>145) {
          const j=inward(x,y,i);
          if(j>=0 && Math.max(data[j],data[j+1],data[j+2])<100) data[k+3]*=1-.65*strength;
        }
      }
      if(!boxes.length) continue;
      const lateral=(.5-x/w)*light.side, depth=.45-y/h;
      const balance=gain+.23*lateral+.09*depth;
      for(let c=0; c<3; c++) {
        const v=data[k+c], tint=light.tint[c];
        const delta=v*balance+tint*(6+.11*v);
        data[k+c]+=strength*clamp(delta,-28,28);
      }
    }
    ctx.putImageData(frame,0,0);
  }

  // Separate a low, tight contact shadow from the broader directional projection.
  // The lowest dense row represents the main body; loose straps may lie below it.
  function shadows(ctx, layer, x, y, light, edge) {
    const w=layer.width, h=layer.height;
    const scale=Math.min(1,700/Math.max(w,h));
    const W=Math.max(1,Math.round(w*scale)), H=Math.max(1,Math.round(h*scale));
    const mask=surface(W,H);
    mask.drawImage(layer,0,0,W,H);
    const pixels=mask.getImageData(0,0,W,H).data;
    let foot=H-1;
    for(let row=H-1; row>=H*.55; row--) {
      const test=Math.max(0,row-Math.ceil(.125*H));
      const mid=Math.max(0,row-Math.ceil(.068*H));
      let overlap=0;
      for(let i=0; i<W; i++) {
        if(pixels[(row*W+i)*4+3]>140 && pixels[(mid*W+i)*4+3]>140 && pixels[(test*W+i)*4+3]>140) overlap++;
      }
      if(overlap>W*.35){foot=row;break}
    }
    mask.globalCompositeOperation='source-in';
    mask.fillStyle='black';
    mask.fillRect(0,0,W,H);
    const pad=Math.ceil(H*.45)+3;
    const shade=surface(W+2*pad,H+2*pad);
    shade.translate(pad,pad);
    const base=foot+1;
    const reach=light.side*.46;
    shade.save();
    shade.translate(0,base);
    shade.transform(1,0,-reach,-.12,0,0);
    shade.globalAlpha=.24;
    shade.filter='blur('+Math.max(2,H*.048)+'px)';
    shade.drawImage(mask.canvas,0,0,W,base,0,-base,W,base);
    shade.restore();
    // Blur each contact band downwards, leaving no halo above the product.
    for(const [offset,blur,opacity] of [[.018,.029,.29],[.005,.008,.49]]) {
      shade.globalAlpha=opacity;
      shade.filter='blur('+Math.max(1,H*blur)+'px)';
      const cut=Math.floor(base*.87);
      shade.drawImage(mask.canvas,0,cut,W,H-cut,0,cut+H*offset,W,H-cut);
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(0,edge,ctx.canvas.width,ctx.canvas.height-edge);
    ctx.clip();
    ctx.drawImage(shade.canvas,x-pad*w/W,y-pad*h/H,shade.canvas.width*w/W,shade.canvas.height*h/H);
    ctx.restore();
  }

  // Distinguish a dense footprint from translucent padding already in the photo.
  // A few isolated pixels should not anchor an entire product.
  function analyze(pixels, w, bounds) {
    const {x,y,w:width,h:height}=bounds;
    let bottom=0, solid=0, soft=0, samples=0, edges=0;
    const stride=Math.max(1,Math.floor(Math.sqrt(width*height/250000)));
    const threshold=Math.max(1,Math.ceil(width*.03));
    const gray=a=>(pixels[a]+2*pixels[a+1]+pixels[a+2])/4;
    for(let j=height-1;j>=0;j--) {
      let count=0;
      for(let i=0;i<width;i++) {
        const k=4*((j+y)*w+i+x);
        if(pixels[k+3]<221) {
          if(!bottom && pixels[k+3]>=8) soft++;
          continue;
        }
        count++;
        if(i%stride || j%stride || i+1>=width || j+1>=height) continue;
        // Examine detail inside the cutout, excluding the outline itself.
        if(pixels[k+7]<221 || pixels[k+4*w+3]<221) continue;
        samples++;
        const v=gray(k);
        if(Math.max(Math.abs(v-gray(k+4)),Math.abs(v-gray(k+4*w)))>=18) edges++;
      }
      if(!bottom){
        if(count>=threshold) bottom=j+1;
        else solid+=count;
      }
    }
    const lowDetail=samples<200 || edges/samples<.003;
    const softTail=bottom>0 && soft>Math.max(3*solid,width*(height-bottom)*.04);
    return {lowDetail,softTail,foot:bottom/height};
  }

  function support(image, source, plan, layout, h) {
    const [cx,requested,width]=layout;
    const H=image.height;
    const light=inspect(image,cx,width);
    const detected=light.edge!==null;
    const floor=detected ? light.edge+clamp(h/H*.3,.085,.13) : null;
    const tail=plan.cutout==='alpha' && source.foot ? (1-source.foot)*h/H : 0;
    const hasShadow=source.softTail && tail>.015;
    // Keep all original pixels in frame. Leave at least 5% of the canvas
    // between the support edge and the visible object, not its soft shadow.
    const minimum=detected && hasShadow ? Math.ceil(100*(light.edge+.05+tail)) : 0;
    const auto=detected ? Math.max(requested, Math.min(95,Math.round(floor*100)),Math.min(100,minimum)) : requested;
    return {light,auto,tail,hasShadow,detected};
  }

  // Measure the physical base at the original scale. Only a clear gap beyond the
  // edge detector's sampling tolerance warrants a separate position candidate.
  function contact(image, source, plan, layout, h) {
    const {light,auto,hasShadow,detected}=support(image,source,plan,layout,h);
    const baseline=layout[1];
    const foot=source.foot ? baseline-(1-source.foot)*h/image.height*100 : null;
    const edge=detected ? light.edge*100 : null;
    const gap=detected && foot!==null ? edge-foot : null;
    const uncertain=gap===null || (!hasShadow && baseline-foot>2.5)
      || (gap>-2.5 && (gap<1 || auto>95 || auto-baseline<gap+2.5));
    const round=v=>v===null ? null : Math.round(v*100)/100;
    return {edge:round(edge),contact:round(foot),baseline,uncertain,
            proposed:!uncertain && gap>=1 ? auto : null};
  }

  function draw(ctx, image, source, plan, layout, override) {
    const [cx,requested,width]=layout;
    const W=image.width, H=image.height;
    const w=Math.round(W*width/100), h=Math.round(W*width/100*source.h/source.w);
    if(w<1 || h<1 || w>W || h>H) throw Error('摆位无法容纳商品，请调整占宽。');
    const {light,auto,tail,hasShadow,detected}=support(image,source,plan,layout,h);
    const baseline=override ?? auto;
    const x=clamp(Math.round(W*cx/100-w/2),0,W-w), y=Math.round(H*baseline/100)-h;
    if(y<0 || y+h>H) throw Error('商品会超出画幅，请调整底边。');
    const layer=surface(w,h);
    layer.imageSmoothingQuality='high';
    layer.drawImage(source.layer,source.x,source.y,source.w,source.h,0,0,w,h);
    finish(layer,source,plan.protect||[],light,plan.cutout!=='alpha');
    // Avoid stacking another broad black projection over a baked-in shadow.
    if(!hasShadow) shadows(ctx,layer.canvas,x,y,light,detected ? light.edge*H : y+h*.8);
    ctx.drawImage(layer.canvas,x,y);
    const contact=source.foot ? (y+h*source.foot)/H : null;
    const uncertain=contact===null || (!hasShadow && tail>.025) || (detected && contact<light.edge+.025);
    return {baseline,edge:detected ? Math.round(light.edge*100) : null,requested,
            contact:contact===null ? null : Math.round(contact*1000)/10,uncertain,hasShadow,
            x,y,w,h,side:Math.round(light.side*100)/100,tint:light.tint.map(v=>Math.round(100*v)/100)};
  }
  // Check against the actual clipped source at full resolution, including holes.
  function invalidRegion(regions, pixels, w, h) {
    return regions.findIndex(box=>{
      if(!Array.isArray(box) || box.length!==4 ||
         !box.every(n=>Number.isFinite(n) && n>=0 && n<=1000)) return true;
      const [l,t,r,b]=box;
      if(l>=r || t>=b) return true;
      for(let y=Math.floor(t*h/1000); y<b*h/1000; y++)
        for(let x=Math.floor(l*w/1000); x<r*w/1000; x++)
          if(pixels[4*(y*w+x)+3]>0) return false;
      return true;
    });
  }
  return {draw,contact,invalidRegion,analyze};
})();
