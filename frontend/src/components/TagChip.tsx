import type { Tag } from "../api/types";

interface TagChipProps {
  tag: Tag;
  onRemove?: () => void;
}

export function TagChip({ tag, onRemove }: TagChipProps) {
  return (
    <span
      className="tag-chip"
      style={tag.color ? ({ "--tag-color": tag.color } as React.CSSProperties) : undefined}
    >
      {tag.name}
      {onRemove && (
        <button
          type="button"
          aria-label={`Remove tag ${tag.name}`}
          onClick={(e) => {
            e.stopPropagation();
            onRemove();
          }}
        >
          ×
        </button>
      )}
    </span>
  );
}

export function TagChips({ tags }: { tags: Tag[] }) {
  if (tags.length === 0) return null;
  return (
    <div className="tag-row">
      {tags.map((t) => (
        <TagChip key={t.id} tag={t} />
      ))}
    </div>
  );
}
