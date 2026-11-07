import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
export function Dialog({
    title,
    children,
    onClose,
}: {
    title: string;
    children: ReactNode;
    onClose: () => void;
}) {
    const ref = useRef<HTMLDialogElement>(null);
    useEffect(() => {
        const dialog = ref.current!;
        dialog.showModal();
        return () => dialog.close();
    }, []);
    return (
        <dialog
            ref={ref}
            aria-label={title}
            onCancel={(e) => {
                e.preventDefault();
                onClose();
            }}
        >
            <div className="dialog-heading">
                <h2>{title}</h2>
                <button
                    className="quiet"
                    onClick={onClose}
                    aria-label="Cerrar ventana"
                >
                    ✕
                </button>
            </div>
            {children}
        </dialog>
    );
}
