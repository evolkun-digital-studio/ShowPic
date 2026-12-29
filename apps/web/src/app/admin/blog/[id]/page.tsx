import BlogEditor from "../_components/BlogEditor";

export default async function EditBlogArticle({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <BlogEditor postId={id} />;
}
