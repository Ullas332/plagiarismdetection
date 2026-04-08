import { useState, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/services/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Upload, FileText, Cloud, X } from "lucide-react";
import { useToast } from "@/hooks/use-toast";

const Evaluation = () => {
  const [mode, setMode] = useState<"local" | "classroom">("local");
  const [files, setFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const { toast } = useToast();

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      setFiles(prev => [...prev, ...Array.from(e.target.files!)]);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const dropped = Array.from(e.dataTransfer.files).filter(f =>
      ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "text/plain"].includes(f.type)
    );
    setFiles(prev => [...prev, ...dropped]);
  };

  const removeFile = (index: number) => {
    setFiles(prev => prev.filter((_, i) => i !== index));
  };

  const handleSubmit = async () => {
    if (files.length === 0) {
      toast({ title: "No files", description: "Please upload at least one file", variant: "destructive" });
      return;
    }
    setUploading(true);
    try {
      await api.uploadEvaluation(files, mode);
      toast({ title: "Success", description: "Evaluation started successfully" });
      navigate("/reports");
    } catch {
      toast({ title: "Error", description: "Failed to start evaluation", variant: "destructive" });
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Evaluation Mode</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <button
              onClick={() => setMode("local")}
              className={`rounded-lg border-2 p-6 text-left transition-colors ${
                mode === "local" ? "border-primary bg-secondary" : "border-border hover:border-muted-foreground"
              }`}
            >
              <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10">
                <FileText className="h-5 w-5 text-primary" />
              </div>
              <p className="font-semibold text-foreground">Local Evaluation</p>
              <p className="text-sm text-muted-foreground">Upload files from your computer for evaluation</p>
            </button>
            <button
              onClick={() => setMode("classroom")}
              className={`rounded-lg border-2 p-6 text-left transition-colors ${
                mode === "classroom" ? "border-primary bg-secondary" : "border-border hover:border-muted-foreground"
              }`}
            >
              <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
                <Cloud className="h-5 w-5 text-muted-foreground" />
              </div>
              <p className="font-semibold text-foreground">Google Classroom</p>
              <p className="text-sm text-muted-foreground">Import submissions from Google Classroom</p>
            </button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Configuration</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm font-semibold text-foreground">Upload Files</p>
          <div
            onDrop={handleDrop}
            onDragOver={e => e.preventDefault()}
            onClick={() => fileInputRef.current?.click()}
            className="flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-border p-12 transition-colors hover:border-muted-foreground"
          >
            <Upload className="mb-3 h-8 w-8 text-muted-foreground" />
            <p className="text-sm text-muted-foreground">Click to upload files or drag and drop</p>
            <p className="text-xs text-muted-foreground">PDF, DOCX, TXT files supported</p>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.docx,.txt"
              className="hidden"
              onChange={handleFileChange}
            />
          </div>

          {files.length > 0 && (
            <div className="space-y-2">
              {files.map((file, i) => (
                <div key={i} className="flex items-center justify-between rounded-lg bg-secondary px-4 py-2">
                  <div className="flex items-center gap-2">
                    <FileText className="h-4 w-4 text-primary" />
                    <span className="text-sm text-foreground">{file.name}</span>
                    <span className="text-xs text-muted-foreground">({(file.size / 1024).toFixed(1)} KB)</span>
                  </div>
                  <button onClick={() => removeFile(i)} className="text-muted-foreground hover:text-destructive">
                    <X className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="flex gap-3">
        <Button onClick={handleSubmit} disabled={uploading}>
          {uploading ? "Processing..." : "Run Evaluation"}
        </Button>
        <Button variant="outline" onClick={() => navigate("/dashboard")}>Cancel</Button>
      </div>
    </div>
  );
};

export default Evaluation;
