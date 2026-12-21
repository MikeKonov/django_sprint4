from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, UpdateView

from .forms import (
    CommentForm,
    PostForm,
    UserCreationFormExtended,
    UserUpdateForm,
)
from .models import Category, Comment, Post

User = get_user_model()
POSTS_PER_PAGE = 10


def _paginate(request, queryset):
    """Пагинация: объект страницы под ключ контекста page_obj."""
    paginator = Paginator(queryset, POSTS_PER_PAGE)
    return paginator.get_page(request.GET.get('page'))


def _publicly_visible(post, now):
    """Виден ли пост широкой публике.

    Пост опубликован, дата публикации прошла, категория существует
    и опубликована.
    """
    return (
        post.is_published
        and post.pub_date <= now
        and post.category is not None
        and post.category.is_published
    )


def index(request):
    """Главная: 10 опубликованных постов на страницу, новые сверху."""
    posts = Post.objects.filter(
        is_published=True,
        pub_date__lte=timezone.now(),
        category__is_published=True,
    ).annotate(
        comment_count=Count('comments')
    ).order_by('-pub_date')
    page_obj = _paginate(request, posts)
    return render(request, 'blog/index.html', {'page_obj': page_obj})


def post_detail(request, pk):
    """Одна публикация.

    Публично доступен только «опубликованный + дата прошла + категория
    опубликована». Снятый/отложенный пост видит лишь его автор;
    всем остальным — 404.
    """
    post = get_object_or_404(Post, pk=pk)
    now = timezone.now()
    is_author = (
        request.user.is_authenticated and request.user == post.author
    )
    if not _publicly_visible(post, now) and not is_author:
        raise Http404('Публикация не найдена')
    return render(request, 'blog/detail.html', {
        'post': post,
        'form': CommentForm(),
        'comments': post.comments.all(),
    })


def category_posts(request, category_slug):
    """Категория; 404 если сама категория не опубликована."""
    category = get_object_or_404(
        Category, slug=category_slug, is_published=True
    )
    posts = Post.objects.filter(
        category=category,
        is_published=True,
        pub_date__lte=timezone.now(),
    ).annotate(
        comment_count=Count('comments')
    ).order_by('-pub_date')
    page_obj = _paginate(request, posts)
    return render(request, 'blog/category.html', {
        'category': category,
        'page_obj': page_obj,
    })


def profile(request, username):
    """Профиль автора: ВСЕ его посты (вкл. отложенные/снятые), новые сверху."""
    user = get_object_or_404(User, username=username)
    posts = Post.objects.filter(author=user).annotate(
        comment_count=Count('comments')
    ).order_by('-pub_date')
    page_obj = _paginate(request, posts)
    return render(request, 'blog/profile.html', {
        'profile': user,
        'page_obj': page_obj,
    })


def register(request):
    """Регистрация: auth/registration/."""
    form = UserCreationFormExtended(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect('blog:index')
    return render(
        request,
        'registration/registration_form.html',
        {'form': form},
    )


@login_required
def edit_profile(request):
    """Редактирование своего профиля (blog/user.html)."""
    form = UserUpdateForm(request.POST or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('blog:profile', username=request.user.username)
    return render(request, 'blog/user.html', {'form': form})


@login_required
def add_comment(request, pk):
    """posts/<post_id>/comment/ — только авторизованные."""
    post = get_object_or_404(Post, pk=pk)
    form = CommentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        comment = form.save(commit=False)
        comment.author = request.user
        comment.post = post
        comment.save()
    return redirect('blog:post_detail', pk=pk)


@login_required
def edit_comment(request, pk, comment_id):
    """posts/<post_id>/edit_comment/<comment_id>/ — только автор коммента."""
    comment = get_object_or_404(
        Comment, pk=comment_id, post_id=pk, author=request.user
    )
    form = CommentForm(request.POST or None, instance=comment)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('blog:post_detail', pk=pk)
    return render(request, 'blog/comment.html', {
        'form': form,
        'comment': comment,
        'post': comment.post,
    })


class PostCreateView(LoginRequiredMixin, CreateView):
    """posts/create/ — только авторизованные; после сохранения профиль."""

    model = Post
    form_class = PostForm
    template_name = 'blog/create.html'

    def form_valid(self, form):
        form.instance.author = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy(
            'blog:profile', kwargs={'username': self.request.user.username}
        )


class PostUpdateView(LoginRequiredMixin, UpdateView):
    """posts/<post_id>/edit/ — право только у автора; шаблон create.html."""

    model = Post
    form_class = PostForm
    template_name = 'blog/create.html'

    def dispatch(self, request, *args, **kwargs):
        post = self.get_object()
        if post.author != request.user:
            return redirect('blog:post_detail', pk=post.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse_lazy(
            'blog:post_detail', kwargs={'pk': self.kwargs['pk']}
        )


class PostDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    """posts/<post_id>/delete/ — подтверждение на готовом create.html."""

    model = Post
    template_name = 'blog/create.html'

    def test_func(self):
        return self.get_object().author == self.request.user

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form'] = PostForm(instance=self.object)
        return context

    def get_success_url(self):
        return reverse_lazy('blog:index')


class CommentDeleteView(LoginRequiredMixin, DeleteView):
    """posts/<post_id>/delete_comment/<comment_id>/ — подтверждение."""

    model = Comment
    template_name = 'blog/comment.html'
    pk_url_kwarg = 'comment_id'

    def get_queryset(self):
        return Comment.objects.filter(
            post_id=self.kwargs['pk'], author=self.request.user
        )

    def get_success_url(self):
        return reverse_lazy(
            'blog:post_detail', kwargs={'pk': self.kwargs['pk']}
        )
