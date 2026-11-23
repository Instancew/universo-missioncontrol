import { useRef, useState } from 'react';
import { GridLayout, useContainerWidth } from 'react-grid-layout';

function SavedGrid({ children, width, columns, storageKey, gap }) {
  const lastManipulation = useRef(0);
  const [saved, setSaved] = useState(() => {
    try {
      return new Map((JSON.parse(localStorage.getItem(storageKey)) ?? []).map(item => [item.i, item]));
    } catch {
      return new Map();
    }
  });
  const rowHeight = 24;
  const height = Math.max(4, Math.round((width / columns * 9 / 16 + gap) / (rowHeight + gap)));
  const tileWidth = Math.floor(12 / columns);
  const savedBottom = children.reduce((bottom, child) => {
    const item = saved.get(child.key);
    return item ? Math.max(bottom, item.y + item.h) : bottom;
  }, 0);
  let newIndex = 0;
  const layout = children.map(child => {
    const item = saved.get(child.key);
    if (item) return item;
    const index = newIndex++;
    return {
      i: child.key, x: (index % columns) * tileWidth,
      y: savedBottom + Math.floor(index / columns) * height,
      w: tileWidth, h: height, minW: 3, minH: 4
    };
  });

  const saveLayout = (items) => {
    lastManipulation.current = performance.now();
    const next = new Map(saved);
    for (const item of items) next.set(item.i, item);
    setSaved(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify([...next.values()]));
    } catch {
      // Keep the layout for the current session.
    }
  };

  return (
    <GridLayout
      width={width}
      layout={layout}
      gridConfig={{ cols: 12, rowHeight, margin: [gap, gap], containerPadding: [0, 0] }}
      dragConfig={{ handle: '.camera-drag-handle' }}
      resizeConfig={{ handles: ['se'] }}
      onDragStop={saveLayout}
      onResizeStop={saveLayout}
    >
      {children.map(child => (
        <div
          key={child.key}
          className="camera-tile-shell"
          onClickCapture={event => {
            if (lastManipulation.current && performance.now() - lastManipulation.current < 150) {
              event.stopPropagation();
              event.preventDefault();
            }
          }}
        >
          {child}
        </div>
      ))}
    </GridLayout>
  );
}

export default function CameraTileGrid({ children, mode = 'quad', view, gap = 12 }) {
  const { containerRef, width, mounted } = useContainerWidth();
  const preferred = { single: 1, list: 1, quad: 2, matrix: 3, wide: 4 }[mode];
  const columns = Math.min(preferred, Math.max(1, Math.floor(width / 230)));
  const storageKey = `rover.cameraLayout.${view}.${mode}.${columns}`;
  return (
    <div ref={containerRef}>
      {mounted && width > 0 && (
        <SavedGrid key={storageKey} width={width} columns={columns} storageKey={storageKey} gap={gap}>
          {children}
        </SavedGrid>
      )}
    </div>
  );
}
