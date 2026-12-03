// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { LayoutOptions } from "../layout/ql";
import { isSpoolLabel, useContentTypeLabel } from "./apps";
import { useLookup, usePreviewImage, type LookupResult } from "./api";
import type { CartItem, ContentType } from "./cart";
import { LabelPreview } from "./LabelPreview";

/**
 * One label as the layout will print it, drawn by the hub from a fresh lookup (the cart, the spool list). The print looks
 * the item up again, so this is a close picture.
 */
export function ItemPreview({ item, tapeMm, layout }: { item: Pick<CartItem, "app" | "id" | "name" | "content_type">; tapeMm: number; layout: LayoutOptions | undefined }) {
  const { t } = useLingui();
  const contentTypeLabel = useContentTypeLabel();
  const lookup = useLookup(item.app, item.id);
  const name = item.name;
  const kind = contentTypeLabel(item.content_type);
  return (
    <section aria-label={t`Preview of ${name}`} className="flex flex-col gap-2">
      {lookup.data ? (
        <PreviewImage
          item={lookup.data}
          contentType={item.content_type}
          tapeMm={tapeMm}
          layout={isSpoolLabel(item.content_type) ? undefined : layout}
        />
      ) : (
        <p role={lookup.isError ? undefined : "status"} className="text-ink-2">
          {lookup.isError ? t`No preview available.` : t`Drawing the label…`}
        </p>
      )}
      <p className="text-small text-ink-2">{t`${kind}, for example ${name}.`}</p>
    </section>
  );
}

function PreviewImage({ item, contentType, tapeMm, layout }: { item: LookupResult; contentType: ContentType; tapeMm: number; layout: LayoutOptions | undefined }) {
  return <LabelPreview preview={usePreviewImage(item, contentType, tapeMm, true, layout)} layout={layout} />;
}
