type Props = {
  /** Two-digit section index, e.g. "01". */
  index: string;
  eyebrow: string;
  title: string;
  description?: string;
};

/** Consistent section opener: indexed kicker, balanced title, lede copy. */
export default function SectionHeading({ index, eyebrow, title, description }: Props) {
  return (
    <div className="flex flex-col gap-5">
      <p className="eyebrow">
        <span className="text-blue">{index}</span>
        <span aria-hidden="true" className="h-px w-8 bg-border" />
        {eyebrow}
      </p>
      <h2 className="section-title">{title}</h2>
      {description ? <p className="section-copy">{description}</p> : null}
    </div>
  );
}
