"use client";

import { Check, Edit2, X, Send } from "lucide-react";

import { Button } from "@/components/ui/button";

interface HITLActionsProps {
  isEditMode: boolean;
  isSubmitting: boolean;
  onApprove: () => void;
  onStartEdit: () => void;
  onConfirmEdit: () => void;
  onCancelEdit: () => void;
  onReject: () => void;
}

export function HITLActions({
  isEditMode,
  isSubmitting,
  onApprove,
  onStartEdit,
  onConfirmEdit,
  onCancelEdit,
  onReject,
}: HITLActionsProps) {
  if (isEditMode) {
    return (
      <div className="flex gap-2">
        <Button
          onClick={onConfirmEdit}
          disabled={isSubmitting}
          size="sm"
          className="gap-1.5 bg-amber-600 hover:bg-amber-700 text-white flex-1"
        >
          <Send className="h-3.5 w-3.5" />
          {isSubmitting ? "Submitting…" : "Confirm edits"}
        </Button>
        <Button
          onClick={onCancelEdit}
          disabled={isSubmitting}
          variant="outline"
          size="sm"
          className="gap-1.5"
        >
          <X className="h-3.5 w-3.5" />
          Cancel
        </Button>
      </div>
    );
  }

  return (
    <div className="flex gap-2">
      {/* Approve */}
      <Button
        onClick={onApprove}
        disabled={isSubmitting}
        size="sm"
        className="gap-1.5 bg-green-600 hover:bg-green-700 text-white flex-1"
      >
        <Check className="h-3.5 w-3.5" />
        {isSubmitting ? "Submitting…" : "Approve"}
      </Button>

      {/* Edit */}
      <Button
        onClick={onStartEdit}
        disabled={isSubmitting}
        variant="outline"
        size="sm"
        className="gap-1.5 border-amber-300 text-amber-700 hover:bg-amber-50"
      >
        <Edit2 className="h-3.5 w-3.5" />
        Edit
      </Button>

      {/* Reject */}
      <Button
        onClick={onReject}
        disabled={isSubmitting}
        variant="outline"
        size="sm"
        className="gap-1.5 border-red-300 text-red-700 hover:bg-red-50"
      >
        <X className="h-3.5 w-3.5" />
        Reject
      </Button>
    </div>
  );
}
